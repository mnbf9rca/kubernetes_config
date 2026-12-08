# Apply workflow and Makefile reference

How manifests get from this repo into a cluster, and how 1Password secrets get into manifests without ever being committed.
The behaviour-changing rules are summarised in `AGENTS.md`; this file is the full reference.

## Secret flow: 1Password → `op run` → envsubst → kubectl

`.env.tpl` is committed and contains only `VAR=op://Vault/item/field` lines — no real values.
**Nothing resolves them into the ambient shell.**
`.envrc` exports exactly one variable, `OP_SERVICE_ACCOUNT_TOKEN`, read from `op://homelab/1pw/service_account_key`.
It assigns to a temporary first and exports second, because `export VAR="$(cmd)"` returns export's status rather than the command's, so a failed `op read` would export an empty token unnoticed.

Every target that needs secrets resolves them lazily, per command, through the Makefile's `OP_RUN := op run --env-file=.env.tpl --`.

Targets that need secrets are split in two: a **public target** that runs the preflight guards — the context assertion, `check-vars-consistency`, the five per-cluster guards and `check-keel-fresh-parity` — in the parent shell, before anything can touch the cluster, then re-enters make under `$(OP_RUN)`; and a private **`_*-inner` target** that does the real work with the values present.
`op run` resolves the `op://` references in `.env.tpl` against the service-account token and injects the real values into the environment of that **one child process**; envsubst substitutes them into the manifests inside that same child.

Because the token itself lives in the shell environment once direnv has exported it, `op run` — and so every build, diff and apply target — works from **any directory in that shell, git worktrees included**.
There is no need to avoid worktrees for work that needs `op` (operator ruling, 2026-08-27).
direnv keys its allow record on path *and* content, though, so a fresh worktree's committed `.envrc` starts unallowed: if direnv reports `.envrc is blocked` on entering one, run `direnv allow` there once.

Why this shape:

- **Nothing long-lived.**
  Secrets exist for the lifetime of a single command, not the lifetime of the shell — or of an agent session that inherited it.
  `printenv` in this directory shows the token and nothing else.
- **Masked output.**
  `op run` masks the child's stdout/stderr, so a stray `echo` or a rendered manifest scrolling past does not leak a value.
  The match is on literal plaintext and does not survive base64 or any other encoding, so masking is a backstop and never the sole protection.
- **Scoped credential.**
  The service account is limited to the vaults this project needs.

> **The old `op inject` + `set -a` model is gone. Do not restore it.**
> `.envrc` no longer contains `set -a; eval "$(op inject -i .env.tpl)"; set +a`, and its absence is deliberate, not an unfinished edit.
> Restoring it would put every secret value back into the ambient environment of every process launched from this directory — the exact exposure the rework removed.
> If an apply target reports a var MISSING, the fix is a line in `.env.tpl`, not an `export` in `.envrc`.

Diagnostics when a value doesn't arrive:

- `make require-vars` — re-enters under `op run` and asserts every `REQUIRED_VARS` entry is set **and** resolved (a value still holding a literal `op://...` string is reported UNRESOLVED, which is what catches a silent resolution failure).
  A healthy tree prints `OK: 42 / 42 required vars set` — one per `REQUIRED_VARS` entry, so the number tracks that list.
- `direnv reload` — only relevant to `OP_SERVICE_ACCOUNT_TOKEN`.
  It does **not** refresh secret values, because no secret value is ever in the shell to refresh; see [rotation](#rotating-a-secret) below.
- If the service account cannot read the referenced vault item, the var reports MISSING even though `.env.tpl` looks right.
  Check vault scope before suspecting the template.

### Rotating a secret

Edit the 1Password item, then re-run the apply target and restart the consuming pod:

```bash
make apply-homelab                       # re-resolves every op:// reference from scratch
kubectl -n <ns> rollout restart deployment/<name>
```

There is **no `direnv reload` step** for a rotated value.
Under `op run`, values are resolved per command at apply time, so the next `make apply-*` picks the new value up automatically.
(`direnv reload` is still the fix if the *service-account token* itself changed, or if `OP_SERVICE_ACCOUNT_TOKEN` is unset in your shell.)

### `op run` masks stdout, not environment variables

An earlier version of this document claimed `op run` sets the child's environment variables to the literal 24-character string `<concealed by 1Password>`.
**That was wrong, and was retested on 2026-08-20.**

What is actually true:

- `op run` passes the **real values** in the child's environment.
  Verified by measuring two secrets of known length — 100 characters and 27 characters — inside the child: both arrived intact.
- What `op run` masks is the child's **stdout/stderr**: any secret value in the output stream is replaced with `<concealed by 1Password>` on the way to the terminal.
- The original diagnostic tell was a coincidence.
  `echo "len=${#ACME_EMAIL}"` returned 24 because that value really is 24 characters long — the same length as the mask string — so the test could not tell a real value from the placeholder.

That distinction is the whole reason `build-*` and `apply-*` are different targets.

**The hazard, which needs no explicit `op run` wrapper because the Makefile already wraps `build-*`:**

```bash
make build-homelab > out.yaml     # every secret in out.yaml is now the 24-char mask
kubectl apply -f out.yaml         # stores <concealed by 1Password> in every Secret
```

The apply reports success and the workloads then fail with garbage credentials — silent corruption that doesn't look like a mistake at the point it happens.
The same applies to `tee`, and to copying a rendered manifest out of terminal scrollback.

`diff-*` and `apply-*` are safe because they keep the rendered stream **inside** the `op run` child and pipe it straight into kubectl, so real values never cross stdout and masking never sees them.
**Render-then-apply is the risky shape; the one-step pipeline is not.**
**Never redirect `diff-*` either** — but not for the reason once given here.
`kubectl diff` redacts a Secret's `data` itself (`--show-secrets` defaults to false and no target here passes it), so `make diff-homelab > out.diff` does not write the Secret values to disk.
What neither mechanism covers is the residual: encoded or JSON-escaped secret material carried by a resource that is *not* a Secret, which kubectl does not redact and `op run`'s literal-plaintext match does not catch.
A file on disk is where that residual gets committed or pasted, so the ban stands as defence in depth, and it also covers a future regression in kubectl's own redaction.
The mechanism block above `diff-homelab` in the `Makefile` sets out what each one covers.
`op run --no-masking` exists and is deliberately not used: an unmasked render is a secret-shaped file on disk waiting to be committed or pasted.

One consequence worth knowing: a changed Secret prints `*** (before)` / `*** (after)`, so the diff tells you **that** it changed and never **what** it changed to.
The server-side comparison and the apply both use the real value.
To confirm a specific secret landed, read it back with `kubectl -n <ns> get secret <name> -o jsonpath=...`.

### Historical: `op inject` resolved commented lines

Kept only so the hazard isn't rediscovered and misapplied.
Under the **old** `op inject` model, `#TAILSCALE_AUTH_KEY=op://...` in `.env.tpl` still resolved — a shell `#` comment did not short-circuit op's template substitution, so secrets could surface from lines that looked disabled.

This no longer applies: `op inject` is used nowhere in this repo, and `op run --env-file` skips commented lines entirely (tested).
A commented-out line in `.env.tpl` today is genuinely inert.

### The envsubst allowlist

`ENVSUBST_VARS` is an explicit allowlist, **passed single-quoted**.
Never call envsubst without one:

- With no allowlist, envsubst substitutes every `${VAR}` token in the stream, including shell variables embedded in upstream manifests (for example `$VOL_DIR` inside local-path-provisioner's helper-pod setup script), breaking them silently.
- With double-quoted args, the shell expands `${VAR}` before envsubst sees it, producing garbage arguments.
  Single-quoting preserves the literal tokens.

The Makefile keeps `ENVSUBST_VAR_NAMES` (plain names) as the single source of truth and derives `ENVSUBST_VARS` (the `${VAR}` form) from it via `foreach`.

### Adding a secret is four edits, not three

1. the `VAR=op://Vault/item/field` line in **`.env.tpl`**,
2. the name in **`ENVSUBST_VAR_NAMES`** in the `Makefile`,
3. the name in **`REQUIRED_VARS`** in the `Makefile` (VPS vars go in the `VPS_*` lists),
4. the `${VAR}` placeholder in the **manifest**.

Older wording in this repo said "three edits" and omitted `REQUIRED_VARS`.
That is wrong: `check-vars-consistency` asserts `ENVSUBST_VAR_NAMES ⊆ REQUIRED_VARS` and **hard-fails** the apply if a substituted var is not also required.

What that check does and does not catch:

| Mistake | Caught? | Result |
|---|---|---|
| In `ENVSUBST_VAR_NAMES`, missing from `REQUIRED_VARS` | **Yes** — `check-vars-consistency` fails the apply | — |
| In `REQUIRED_VARS`, missing from `.env.tpl` | **Yes** — `require-vars` reports MISSING | — |
| Missing from **`ENVSUBST_VAR_NAMES`** | **Yes, but at apply time only** — the Makefile's `PLACEHOLDER_SCAN`, inside `apply-homelab` / `apply-vps` | envsubst never substitutes the token, so the literal `${VAR}` survives the render. The scan runs after the render and before kubectl, names every surviving `${VAR}` whose name is declared in `.env.tpl`, and hard-fails — so nothing is applied. Note the asymmetry: `diff-*` does **not** run it, so a diff can look clean while the apply refuses. A placeholder whose name is in *neither* list is still invisible to it |

That third row is the reason to treat the allowlist edit as the one to double-check.
To confirm no placeholder survived the render after adding a var, run:

```sh
make build-<cluster> | grep -F "$(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/${\1}/p' .env.tpl)"
```

The `sed` turns every name in `.env.tpl` into a `${VAR}` pattern, so the grep matches only this repo's placeholders and prints nothing on a clean tree.
Because the pattern comes from `.env.tpl`, not `ENVSUBST_VAR_NAMES`, it catches a var added to `.env.tpl` but forgotten from the allowlist.
Do not use a bare `grep -F '${'` — the rendered stream contains ConfigMap-mounted shell scripts whose parameter expansions (for example `${1:-}` and `${HC_UUID}`) match it dozens of times.

That grep is now also a target.
`PLACEHOLDER_SCAN` is the same logic as a Makefile macro, run inline by `apply-homelab` and `apply-vps` against the exact bytes they are about to apply; `make check-placeholder-coverage` runs it over both trees on its own.

`TAILSCALE_AUTH_KEY` is deliberately **not** in `ENVSUBST_VAR_NAMES`: auth keys are one-shot and only needed for initial node registration, so steady-state config must never contain one.
`make bootstrap-tailscale` has its own dedicated allowlist and reads the key from the ambient environment, which is why that one target expects an `export`.

### Multi-line secrets bypass envsubst

Multi-line values (like `rclone.conf`) break YAML parsing after substitution.
The escape hatch is a dedicated Makefile target that calls `op read` and pipes into `kubectl create secret ... --dry-run=client -o yaml | kubectl apply -f -`.
`make create-jotta-secret` is the canonical pattern.
Use it only for secrets that genuinely can't be single-line; everything else flows through envsubst.

1Password **document** items such as the legacy `health-cloudflared` need `op document get`, not `op read` — document items don't expose a plain field.

## Makefile targets

### Homelab

| Target | What it does |
|---|---|
| `check-tools` | Asserts `kubectl kustomize envsubst op direnv talosctl omnictl jq shellcheck` are on PATH |
| `check-context` | Asserts `kubectl current-context == cynexia-homelab` (override with `HOMELAB_CONTEXT=`) |
| `check-vars-consistency` | Asserts `ENVSUBST_VAR_NAMES` ⊆ `REQUIRED_VARS`. Runs in the parent shell, before the `op run` child exists. Cannot detect a var *missing* from `ENVSUBST_VAR_NAMES` — `PLACEHOLDER_SCAN` inside `apply-*` does |
| `check-placeholder-coverage` | Renders both trees and asserts no `${VAR}` declared in `.env.tpl` survived envsubst. `apply-homelab`/`apply-vps` run the same scan inline instead of depending on this target, so they pay no second render |
| `check-job-ttl` | Asserts every standalone `kind: Job` sets `ttlSecondsAfterFinished`, across both clusters. `check-job-ttl-homelab` scopes it to one cluster and runs in the `diff-homelab`/`apply-homelab` preflight |
| `check-script-substitution` | Asserts no `configMapGenerator` script names an envsubst-allowlisted variable, across both cluster trees. `check-script-substitution-homelab` scopes the *scan* to one tree — both allowlists still apply — and runs in the `diff-homelab`/`apply-homelab` preflight |
| `check-ping-bodies` | Asserts no healthchecks.io ping body and no uptime-kuma heartbeat message is built from a command's output, across both cluster trees — it recognises a sink by function name, never by destination host. `check-ping-bodies-homelab` scopes the scan to one tree and runs in the `diff-homelab`/`apply-homelab` preflight. Read its `OK:` line's sink-call count per file, not in aggregate |
| `check-script-lint` | Lints every script the clusters run, from the **rendered** stream rather than the source tree, plus the repo's Python. `check-script-lint-homelab` scopes the render to one cluster and runs in the `diff-homelab`/`apply-homelab` preflight. See below |
| `check-renovate-scope` | Checks pinned-image scope and floating-workload keel annotation names from both renders; Jobs and CronJobs may float without keel. `check-renovate-scope-homelab` scopes it to one cluster and runs in the `diff-homelab`/`apply-homelab` preflight as the fifth per-cluster guard and the third render-based one. See below |
| `check-keel-fresh-parity` | Asserts the two `ops/keel-fresh` copies — runner script and CronJob manifest — differ only inside a stated allowlist. **The one guard with no per-cluster half**, because it compares the two trees against each other; it runs whole on both halves of all four chains. See below |
| `require-vars` | Re-enters under `op run` and asserts every `REQUIRED_VARS` entry is set and not still an `op://` reference |
| `build-homelab` | `kustomize build homelab/ \| envsubst` to stdout under `op run`. **PREVIEW ONLY — secret values are masked.** No cluster contact. Never redirect this to a file and apply it |
| `diff-homelab` | Same pipeline into `kubectl diff`, inside the `op run` child (real values, printed diff masked) |
| `apply-homelab` | Same pipeline into `kubectl apply` with real values, after the guards above |
| `create-jotta-secret` | Imperative Secret creation for jottacloud-backup (multi-line rclone config) |
| `create-jotta-archive-secret` | Fail-closed Secret creation for Archive; resolves and validates every field before applying the multi-line rclone config |
| `apply-talos` | envsubst + `omnictl apply` over `homelab/talos/machineconfig-patches/*.yaml`, under `op run` with `_assert-vars` first. No patch contains a `${VAR}` today, so the envsubst pass is a no-op, but the wrapper is already in place for one that does |
| `bootstrap-tailscale` | One-shot Tailscale extension bootstrap for a node (see below) |
| `clear-tailscale-bootstrap` | Removes the one-shot bootstrap ConfigPatch |

### VPS

| Target | What it does |
|---|---|
| `check-vps-context` | Asserts `kubectl current-context == cynexia-vps` (override with `VPS_CONTEXT=`) |
| `check-vps-vars-consistency` / `require-vps-vars` | VPS equivalents of the homelab preflights |
| `check-job-ttl-vps` / `check-script-substitution-vps` / `check-ping-bodies-vps` / `check-script-lint-vps` | The per-cluster halves of the repo-wide checks, run in the `diff-vps`/`apply-vps` preflight. Scoping them per cluster is the point: a VPS-only fault must not block `apply-homelab`, and vice versa |
| `check-renovate-scope-vps` | The VPS half of the update-mode guard, scoped to the `vps/` render, and the fifth per-cluster guard in the `diff-vps`/`apply-vps` preflight. It keeps its own row rather than joining the one above because it arrived later, in the commit that widened Renovate's scope far enough for it to pass. See below |
| `check-keel-fresh-parity` | The same guard, unscoped, in the `diff-vps`/`apply-vps` preflight too. There is no `-vps` half of it — see the homelab table above |
| `build-vps` / `diff-vps` / `apply-vps` | Same pipeline and the same masking split over `vps/` with `VPS_ENVSUBST_VARS` |
| `route-vps-dns` | `cloudflared tunnel route dns cynexia-vps <host>` for every hostname in `vps/bootstrap/cloudflared/cloudflared.yaml` |
| `create-cloudflared-secret` | Imperative Secret creation for the VPS tunnel creds from `op://VPS/cloudflared/credentials-json` |

Targets that read fields imperatively — `create-jotta-secret`, `create-jotta-archive-secret`, `create-hermes-ssh-secret` and both `create-*-cloudflared-secret` targets — call `op read` / `op document get` directly rather than going through `op run`; they authenticate with the same service-account token from `.envrc`.
**No influx target touches 1Password at all**, and that is worth stating because one used to: `health-influx-bucket-bootstrap` runs entirely through the in-pod `influx` CLI and `jq`, so the admin token stays inside the cluster instead of landing in this shell's argv where `ps` can read it. The Garmin v1 password the deleted `health-influx-bootstrap` read with `op read` now lives in the already-done paragraph in [homelab-health.md](homelab-health.md).

The VPS block is a deliberate copy-paste of the homelab block rather than a parameterised macro — reading `apply-vps` top to bottom is clearer than chasing a generated target, and two clusters is not enough to justify the abstraction.

### Health namespace

| Target | What it does |
|---|---|
| `create-homelab-cloudflared-secret` | Recreates the shared homelab tunnel's creds Secret in `cloudflared` via `op document get` on the stable legacy document ID |
| `route-homelab-dns` | CNAMEs for every hostname in `homelab/bootstrap/cloudflared/cloudflared.yaml` onto the existing tunnel UUID |
| `health-influx-bucket-bootstrap` | `BUCKET=<name>`. Creates one bucket with infinite retention and mints one read-and-write ingest token on it. Prints that token for pasting into 1Password; touches the shared read token not at all, and applies nothing |
| `health-upgrade` | Creates a one-off Job from `cronjob/influx-backup`, waits for it, tails the log and **stops** — the pre-upgrade dump of InfluxDB, and nothing else. The script's sizes and counts arrive on the log's `detail:` line, which the target tails; the one-line heartbeat sent to the `health-influx-backup` monitor carries only the verdict and `buckets=`. Applies nothing, merges nothing, edits no pin. See [homelab-health.md](homelab-health.md) |

### Hindsight namespace

| Target | What it does |
|---|---|
| `hindsight-upgrade` | The same shape one namespace over: a one-off Job from `cronjob/hindsight-pg-dump`, waited on, then stop. See [hindsight.md](hindsight.md) |

### `check-script-lint`: linting what the cluster actually runs

Until this landed, nothing the repo could run looked at any of its shell or Python scripts.
There was no shellcheck target, no ruff, no pyflakes, no test runner, no `.github/workflows` and no pre-commit hook — every shellcheck result that ever appeared in a review came from an agent typing the command by hand.
That is the same defect `check-job-ttl` and `check-script-substitution` were each created to fix, and the fix is the same: `scripts/check-script-lint.py`, wired as a per-cluster preflight prerequisite of `diff-*` and `apply-*`.

Four decisions in it are load-bearing.

**It lints the render, not the source tree.**
`homelab/backup/restic-cronjob.yaml` carries roughly 720 lines of shell inline in a YAML block scalar, which a source-tree lint walks straight past.
So the check runs `kustomize build` and pulls the shell back out of the rendered stream — from ConfigMap `data:` keys (what a `configMapGenerator` produces) and from block scalars inside a container's `args:`/`command:` list.
The language of an inline block comes from the interpreter the same container names in its `command:`.
A block whose interpreter cannot be identified is reported as *could not run*, never skipped: an unlinted block of shell is exactly the hole the check exists to close.

Findings are reported against the source file wherever the snippet can be located there — exact contiguous match allowing a constant indent — so `homelab/backup/restic-cronjob.yaml:52` is somewhere you can go and edit, not a line number in a 22,000-line render.

**`shellcheck -s sh`, never `-s bash`.**
These scripts run under busybox ash (`restic/restic`, `alpine/k8s`) and dash.
`-s bash` would suppress SC3040 and the whole SC3xxx portability family, which are the findings that matter here: a bashism in an ash container is a backup job failing at 03:00, not a style nit.
`-s` overrides the shebang, which is the point.
The deliberate `# shellcheck disable=` directives in the scripts are honoured as written.

**Upstream findings are advisory.**
`local-path-config`'s `setup`/`teardown` keys really do run on the node, so they are linted and reported — but they come from a remote base and cannot be fixed here, only forked.
Failing every apply on somebody else's style warning produces a gate people route around, and a routed-around gate protects nothing.
A snippet counts as ours when it can be located in a repo file; the upstream ones are named in the OK output, so one of your own that stops resolving is visible rather than silently downgraded.

**Missing tools are reported, never silently passed.**
Exit 1 means a finding; exit 2 means the check could not run — same convention as `check-job-ttl`, and it matters for the same reason: a `kustomize build` that never rendered tells you nothing about the scripts in it.
`shellcheck` is treated as required (it is in `check-tools`; `brew install shellcheck`) because skipping it restores the hole.
The Python phase always compiles every `*.py` and runs every `test_*.py` — both stdlib, so both always available — and runs a real linter only if `ruff`, `pyflakes` or `flake8` is installed, printing an explicit `SKIP` naming what it probed when none is.
As of 2026-08-21 none is installed on the workstation, so Python is syntax-checked and tested but **not** linted.

The Python phase is repo-wide whichever cluster is named: it needs no render and no cluster, so scoping it per-cluster would only leave the repo's own tooling scripts unguarded.

### `check-renovate-scope`: one container, one update mode

Every workload on both clusters floats unless no floating channel exists.
Floating Deployments, DaemonSets and StatefulSets carry the full keel annotation set, including keel itself on `latest`.
Floating Jobs and CronJobs use `imagePullPolicy: Always` without keel annotations.
The only repo-owned runtime image pin is the `alpine/k8s` backup toolbox, which has no floating channel and receives Renovate version and digest proposals.
Talos, Kubernetes and homelab remote-base bundles remain interactive updates a few times a year through `/update-estate`.

An entirely pinned workload carrying keel annotations is frozen while looking covered, because `keel.sh/match-tag` on a pin only refreshes the digest.
An incomplete keel annotation set is worse than none, because without `match-tag` keel silently downgrades a semver tag to `:latest`.
A pinned tag outside Renovate's scope receives no proposals; `homelab-update-watch` checks dashboard lookup failures, not scope coverage.

The version this replaced could see none of that.
It asked whether a *file* mentioned `keel.sh/policy` anywhere and whether a *file* pinned any image, so a file holding one keel-managed Deployment and one pinned CronJob passed on the Deployment's annotations and the CronJob was never examined.
Namespaces are a render property too: `kustomization.yaml` can set one, and a directory name is not a namespace.

So the guard renders each cluster with its own `kustomize build` — an identical render to the one `check-script-lint` produces, not a shared one — and judges **one container at a time**.

The following decisions determine its verdicts.

**keel annotations are a workload property, not a container property.**
keel reads the workload's annotations and applies them to the images it can track, which are the floating ones.
The guard permits a pinned sidecar beside a floating app if that pin is inside Renovate's scope.
Before the switch to floating sidecars, applying the workload's annotations to each pin incorrectly classified four VPS sidecars as frozen.
The frozen verdict therefore needs the whole workload — keel annotations present *and* nothing floating anywhere in it, so the annotations can only be about a pin.

**Major-version and PostgreSQL streams are floating.**
The guard recognises `2`, `v3`, `pg17`, `16-alpine`, `17-alpine` and `3-alpine` alongside `latest`, `stable` and `release`.
It also recognises `main`, `master`, `edge`, `-latest` suffixes such as `postgresql-latest`, and `latest-` prefixes.
Dotted versions such as `alpine:3.20`, `traefik:v3.3.0`, `postgres:16.4-alpine` and `pgvector/pgvector:0.8.1-pg17` remain pins.
A digest pins the image even when its tag names a floating channel.

**Remote-base images are advisory, in every mode.**
An image named by no file in the cluster's own tree came from a remote base — cert-manager, the CSI drivers, local-path-provisioner — so nothing here can edit the reference; it moves only when the base's own ref moves.
That is not the same as unreachable: the VPS local-path base is pinned as `?ref=v0.0.37`, which the kustomize manager parses, so Renovate proposes that bump even though the guard still calls the image advisory.
Failing an apply on somebody else's manifest produces a gate people route around, so those are printed as advisories and do not fail the check, exactly as `check-script-lint` treats upstream findings.
Ownership is therefore established *before* any verdict, not only before the scope one: a remote base that ever shipped keel annotations on a pinned tag would otherwise hard-fail an apply over a manifest this repo cannot edit.

**The ownership lookup is confined to the cluster being analysed**, and that confinement is load-bearing.
Both trees previously named the same pinned restic and keel images, so a repo-wide lookup let a watched homelab file vouch for a VPS container nothing watched.
Simulated with scope widened to `homelab/**` alone, a repo-wide lookup dropped the VPS render from nine findings to six — `restic-backup`, `restic-init` and `keel` all fell silent while `vps/backup/*.yaml` and `vps/bootstrap/keel/keel.yaml` were still genuinely unwatched.
The lookup also compares extracted image values rather than searching raw file text, because a substring search matches prose and has no right boundary (`alpine:3.2` would be "owned" by any file naming `alpine:3.20`).

Scope is still a file question, because `managerFilePatterns` matches paths: for each pin the guard locates the repo file(s) naming it and requires one of them to be matched by a `kubernetes.managerFilePatterns` entry and not excluded by `ignorePaths`.
This is structural coverage; the guard does not evaluate package-rule enablement or verify registry lookups.
Both manager blocks are validated for patterns that match nothing, `kubernetes` and `kustomize`, because a typo in either is the same silent-scope failure.
`enabledManagers` is validated too: it is a whitelist, so a `kustomize` block added without adding `kustomize` to that list is inert configuration that reads like coverage, and dropping `kubernetes` from it makes every scope verdict vacuous.
Invalid manager configuration is exit 2; a valid pattern matching no scanned file is exit 1.
Exit 1 means a finding; exit 2 means the check could not run.

**Floating controllers need all four keel annotation names.**
An incomplete set fails on any tag; an entirely pinned workload with keel annotations fails as frozen.
A floating tag without keel fails on Deployments, DaemonSets, StatefulSets, ReplicaSets and bare Pods.
Jobs and CronJobs may float without keel, regardless of their namespace or workload name, with effective `imagePullPolicy: Always`.
The guard checks this policy for every repo-owned floating container, init containers included: an omitted policy defaults to `Always` for `latest` or an untagged image, and `IfNotPresent` otherwise.
An explicit `IfNotPresent` on `latest` fails too; immutable pins and remote-base advisories retain their existing treatment.
The guard checks annotation names, not their values.

Renovate disables updates for the selected floating channels with a Kubernetes-only `matchCurrentValue` rule, preserving PostgreSQL major streams.
Digest pinning is off for `homelab/**/*.yaml` and `vps/**/*.yaml`, with an override for `alpine/k8s`.
MCP build inputs retain automerge after their checks and stability wait; no monthly schedule remains.

**`check-renovate-scope-homelab` and `check-renovate-scope-vps` each run in their cluster's `diff-*` and `apply-*` preflight**, on the public half, as of the 2026-08-26 commit that widened Renovate to `homelab/**` and `vps/**`.
Each chain now reads the same way: a context assertion, a vars-consistency check, **five per-cluster guards** — `check-script-substitution`, `check-job-ttl`, `check-ping-bodies`, `check-script-lint` and `check-renovate-scope`, each running as its own cluster's half — and one guard that has no half, `check-keel-fresh-parity`.

Three of the five are **render-based**: `check-job-ttl`, `check-script-lint` and `check-renovate-scope` each shell out to a full `kustomize build`.
`check-script-substitution` and `check-ping-bodies` do not — they scan source files under the cluster trees.
That subset decides wiring, not just vocabulary: the render-based three are on the public half of the split only, because duplicating a full build onto the inner half would double every apply's render cost.
See the `GUARD PLACEMENT` block in the `Makefile` before moving any of them.

`check-keel-fresh-parity` sits with the cheap two on **both** halves, and is the odd one out on scope rather than on cost.
It compares `homelab/ops`'s `keel-fresh` copy against `vps/ops`'s, so "the VPS half of a homelab-versus-VPS comparison" is not a thing that exists; it takes no cluster argument and rejects one.
The consequence: **a divergence introduced in the VPS copy blocks `apply-homelab` too.**
That is a ruling rather than a side effect.
A divergence means one cluster's dead-man's-switch may be broken, and nothing in the divergence itself says which, so neither cluster moves until it is resolved.
A per-cluster split would not even be coherent: the guard compares both trees, so a homelab-only variant would fail on a VPS-only edit anyway.
The coupling is the kind that gets routed around under time pressure; the answer is that the guard names the offending line and the fix — finish the edit.
What it allows through is a short, stated list — the two copy notes, the image floor, the schedule, the monitor name, the runner-script and manifest paths, the `nodeSelector`, the 1Password vault path and the token variable — and everything else must match byte for byte.
Its own header carries the list and the reasoning.

The current `IMAGE_FLOOR` values are 20 for homelab and 12 for VPS, counting deduplicated images across keel-annotated workloads.

Arming the update-mode guard originally needed wider scope because pinned images then existed outside the three watched homelab trees.
Any future repo-owned pin outside Renovate's scope still fails the guard.
Wiring a guard into a preflight it does not pass makes an apply impossible and teaches the next person to route around the gate.
Widen scope, prove a clean run against both renders, then arm — never the reverse.

## Talos machine config patches

Each file under `homelab/talos/machineconfig-patches/` is a full Omni `ConfigPatches` resource (flat `metadata.type` schema, **not** a Kubernetes `apiVersion`/`kind` wrapper — copy an existing patch rather than writing one from scratch).
`make apply-talos` iterates them, runs envsubst, and calls `omnictl apply` per file.
It skips `*.tpl` files, which are templates for the one-shot Tailscale bootstrap rather than steady-state patches.

Why the temp-file dance in the recipe: `omnictl apply -f -` does **not** accept stdin — the `-` is read as a literal filename and fails `stat -: no such file`.
Native stdin support was rejected upstream (siderolabs/omni#1193, closed "not planned", Dec 2025).
So each patch is substituted into a `mktemp` file that is `shred`ed on every exit path via `trap`, inside a subshell with `set -euo pipefail`.

`apply-talos` is **homelab-only** — its glob is hardcoded to `homelab/talos/machineconfig-patches/`.
`vps/talos/machineconfig-patches/` has no Makefile target; those patches are applied by hand with `omnictl apply -f <file>`.

### Tailscale extension updates

Tailscale on the homelab Talos host is an immutable system extension, not a Kubernetes workload.
Its binary version comes from the selected Talos release's extension catalog; Keel and host package auto-updates do not update it.
Check the offered version before promising the latest upstream client:

```bash
omnictl get talosextensions <talos-version> -o json | jq '.. | objects | select(.name? == "siderolabs/tailscale") | {name, version, ref, digest}'
```

Omni's Talos upgrade retains the selected extension set and installs the versions in that catalog.
Preserve `siderolabs/tailscale` and `siderolabs/qemu-guest-agent`, then verify `talosctl get extensions` and subnet routing after reboot.
Changing the ExtensionServiceConfig changes settings, not the embedded binary.
An ordinary upgrade retains the node identity and does not need the bootstrap below.
The separate Ubuntu video VM follows its native stable package updates; the VPS Talos nodes have no Tailscale extension.

### Tailscale bootstrap

Node registration on the tailnet needs a one-shot auth key with `tag:server`, which must never live in steady-state config.
The flow:

```bash
export TAILSCALE_AUTH_KEY=tskey-auth-...        # mint fresh with tag:server in the Tailscale admin
make bootstrap-tailscale                        # applies a machine-scoped ConfigPatch
tailscale status                                # confirm the node joined (~30s)
make clear-tailscale-bootstrap TALOS_MACHINE_ID=<id>
unset TAILSCALE_AUTH_KEY
```

`TALOS_MACHINE_ID` auto-detects the single homelab machine; set it explicitly for multi-node rollouts.
**Always clear the patch afterwards** — leaving it behind is a disaster-recovery tripwire: on a state-volume wipe the node would try to re-auth with an already-consumed key.
Do not cache consumed keys in 1Password.

## A new namespace has to land before the things inside it

**`make diff-<cluster>` aborts entirely — not partially — when the branch adds a resource in a namespace the cluster does not have yet.**
It fails with:

```
Error from server (NotFound): namespaces "ops" not found
```

`kubectl diff` server-side dry-runs every object, and the API server rejects a namespaced object whose namespace does not exist.
One such object kills the whole diff, so you get no list at all, for any resource.
Nothing in the guarded targets creates the namespace first: `diff-*` never writes, and `apply-*` would create it happily but reading the diff first is the discipline this repo runs on.
Hit on 2026-08-26 adding `vps/ops`.
When an approved branch already carries both the new Namespace and its workloads, stage only that Namespace from the committed render with an explicit kubectl `--context`, then rerun the entire filtered `make diff-<cluster>` before applying the workload.
NetAlertX needed this on 2026-10-09; creating only its Namespace leaves the pre-apply resource diff intact.

**Split the change across two applies.**
Both halves stay inside the guarded targets, so nothing is done by hand:

1. Add only the `Namespace` to the cluster's `bootstrap/namespaces.yaml`, and leave the new directory out of the cluster's top-level `kustomization.yaml`.
   A Namespace is cluster-scoped, so it dry-runs cleanly.
   `diff` then `apply`.
2. Add the directory and its workloads.
   The namespace now exists, so the diff reads normally and you see the full resource list before applying it.

The fallback, when the split is genuinely not worth it, is to apply the Namespace document alone straight from the render:

```bash
test "$(kubectl config current-context)" = "cynexia-vps" || exit 1
kustomize build vps/ | <select the one Namespace document> | kubectl apply -f -
```

Two conditions before doing that, and they are not optional.
**Assert the context explicitly**, because this bypasses `check-vps-context`, which is the guard standing between you and applying the VPS tree to the homelab cluster.
And **confirm the object carries no `${VAR}`**, because it also bypasses the `PLACEHOLDER_SCAN` that stops a literal placeholder reaching a Secret — a bare Namespace never does, which is exactly why this is safe for a Namespace and for nothing larger.
Take the document from the render rather than retyping it, so what you apply is the object `apply-*` will reconcile a minute later.

## `configured` is not drift

`make apply-homelab` permanently reports `configured` (not `unchanged`) for a known, benign set of resources.
**Don't chase it.**

- Every Secret shows `configured` on every apply, forever: `stringData` is write-only server-side (the API server never stores it back for comparison), so client-side apply's `last-applied-configuration` can never converge.
  The same write-only fold has a sharp edge: removing a `stringData` key from a Secret manifest does not remove the folded `data` key on apply, and `kubectl diff` never shows it, so remove the live key with a JSON patch — `kubectl -n <ns> patch secret <name> --type=json -p '[{"op":"remove","path":"/data/<key>"}]'` (hit on 2026-10-20 with `health-cloudflare`'s `zone-tags`).
- Same for objects whose fields the API server silently normalises away — a PV declaring `storageClassName: ""`, for example, which the server drops from `spec` entirely.
- Same for cert-manager's webhook configs, whose `caBundle` is injected post-apply by cainjector.

Verified 2026-07-27: `kubectl diff` over these resources is empty and `kubectl apply --dry-run=server` is byte-identical to live state — the `caBundle` survives intact, so this is **not** the classic cert-manager-caBundle-gets-stripped footgun.
`kubectl diff` showing nothing is the ground truth; `configured` in apply output is not evidence of drift.

**That list is a set of examples, not a closed membership test, and treating it as one produces false alarms.**
These applies are client-side (`kubectl apply -f -`), and kubectl prints `unchanged` only when the three-way patch it computes locally is empty — so any object whose stored `last-applied-configuration` differs from the render in a way the server normalises away prints `configured` while `kubectl diff` reports nothing.
What is in that set is a property of the object's history, not of its kind.
Any resource can end up in that state; nothing about being a Secret, a PV or a webhook config is required.
On 2026-08-28 `cronjob/jottacloud-backup-scheduled` and `cronjob/cloudflare-analytics` each reported `configured` on a converged tree, appearing in no diff before or after, and a re-run `make diff-homelab` returned nothing at all.

So decide it by the mechanism rather than by the list:

> A resource that is **absent from the immediately-preceding diff** and whose **re-run diff is also empty** is a patch the server converges away, not drift.

A resource the diff *does* name is a real change, and the concurrent-branch rule in `AGENTS.md` applies to it: prove which branch deployed it before you accept it.
Do not go enumerating the class by experiment — the membership moves with every apply, and the rule above does not.

A `restic-init` Job named as a **create** in a `diff-homelab` or `diff-vps` taken more than 24 hours after the last apply is neither drift nor a revert.
Both clusters set `ttlSecondsAfterFinished: 86400` on that Job, so it is garbage collected a day after it completes and the next diff proposes it again; its script is a no-op when the repository already exists.
