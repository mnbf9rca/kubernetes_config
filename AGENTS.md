# Kubernetes Config Repository

Personal Kubernetes cluster config: a home media/downloads stack plus a health-data pipeline on **Talos Linux** (managed by Omni), and a second public-facing Talos cluster on a Hetzner VPS.

This file holds **the rules and conventions only**, in short form, with pointers to the reasons, incidents and procedures under `docs/`.
Keep it under 30,000 bytes: Codex loads only the first 32,768, so the most safety-critical rules come first.

## Rules that must not be broken

### Secrets and publication

- **This repo is public. Never commit plaintext secret values.**
  Use `${VAR}` placeholders only; Secret manifests under `*/secrets/` contain nothing else.
  Never write the Omni service URL, sign-in identity, or any other credential-adjacent value into a committed file — reference it as an `op://` path and read it at run time.
  Detail: `docs/operations/apply-workflow.md#this-repo-is-public`.
- **Secrets reach manifests through `op run` + envsubst, resolved per command.**
  `.env.tpl` holds only `VAR=op://Vault/item/field` lines, and `.envrc` exports **only** `OP_SERVICE_ACCOUNT_TOKEN` — no secret value ever enters the ambient environment.
  **The old `set -a` + `op inject` block in `.envrc` is gone deliberately — do not restore it.**
  `op run`, and so every build/diff/apply target, works from any directory in a shell that holds the token, git worktrees included: no avoiding worktrees for `op`-dependent work (operator ruling, 2026-08-27).
  After creating a worktree, run `scripts/reauth.sh` from the main checkout to authorize its `.envrc` before opening the agent's tab.
  A non-interactive shell such as Codex's `zsh -lc` has no direnv hook: it must inherit the token when the agent starts and run `scripts/reauth.sh --seat`.
  If the token is absent, stop and restart the agent from a shell where direnv has loaded; re-evaluating `.envrc` per command does not fix it and can trigger 1Password desktop prompts.
  Detail: `docs/operations/apply-workflow.md#secret-flow-1password--op-run--envsubst--kubectl`.
- **Never render-then-apply, and never redirect `diff-*` to a file.**
  `op run` passes real values to the child and masks only its output, so `make build-homelab > out.yaml` followed by `kubectl apply -f out.yaml` stores `<concealed by 1Password>` in every Secret.
  A redirected diff can carry encoded or JSON-escaped secret material in a resource that is not a Secret, which neither `kubectl diff` nor `op run` redacts.
  Detail: `docs/operations/apply-workflow.md#op-run-masks-stdout-not-environment-variables`.
- **An agent reads a diff through a filter, because its terminal is a transcript.**
  Read every resource the diff names, and never print a resolved secret.
  To get the resource list:

      make diff-homelab 2>&1 | grep -E '^diff -u -N' | sed -E 's#.*/(LIVE|MERGED)-[0-9]+/##' | awk '{print $NF}' | sort -u

  On an empty list, re-read through the masking pipeline below, which passes guard error text through.
  To read the body, with long base64-looking values masked:

      make diff-homelab 2>&1 | sed -E 's/^([-+ ]?[[:space:]]*[A-Za-z0-9_.-]+:[[:space:]]+)[A-Za-z0-9+/=]{24,}[[:space:]]*$/\1<redacted-base64>/'

  When a session's tooling refuses either pipeline, read every resource the list names directly instead: the live object with `kubectl get <kind> <name> -n <ns> -o yaml`, plus the branch diff for the file that renders it.
  Never skip the read, and never change either command into one that redirects to a file.
  Detail: `docs/operations/apply-workflow.md#an-agent-reads-a-diff-through-a-filter`.
- **Secret disclosure → honesty box.**
  If you (human or agent) expose a real secret value anywhere it doesn't belong — terminal output, an agent report/transcript, chat, a log or scratch file — do two things immediately: (1) tell the operator in your next message, and (2) append a row to `secrets-to-rotate.md` at the repo root identifying the secret by its `op://` reference or k8s secret/key, how it was disclosed, and by whom.
  Identifiers only — never the value.
  Err on the side of logging, even when the exposure feels harmless.
  A suspected exposure is not a reason to stop work: log it, say so, and carry on.
  Before you open a pull request, read the whole diff against master (`git diff origin/master...HEAD`) for secret values; name anything you find in the pull request body, and add the honesty-box row.
  Detail: `docs/operations/apply-workflow.md#secret-disclosure-and-the-honesty-box`.
- **Know the difference between a secret and an identifier.**
  Ask "what can someone *do* with this?", not "does it look secret?".
  1. **Secrets grant access**: tokens, passwords, private keys, API keys, session cookies, the 1Password service-account token.
     Disclosure means honesty box **and** rotation.
  2. **Spam-target identifiers** (healthchecks.io ping UUIDs, uptime-kuma push tokens) grant no access but let a stranger report a heartbeat.
     Keep them out of this repo (`op://` reference only) and type them `[text]` in the vault; a transcript or a pod log is **not** a disclosure, and they need **no rotation** and **no honesty-box row**.
  3. **Ordinary identifiers** (restic repository URIs, bucket names, Cloudflare zone IDs, PVC UUIDs, namespaces, FreshRSS usernames, hostnames) are not sensitive at all.
     They are fine in pod logs, ping bodies and agent output; keep the account-identifying ones out of committed files.

  `ENVSUBST_VAR_NAMES` membership is not a secrecy classification: do not infer sensitivity from that list.
  Detail: `docs/operations/apply-workflow.md#a-secret-is-not-an-identifier`.
- **Nothing ships in the operator's name without explicit approval.**
  Upstream pull requests, issues on third-party trackers, pushes to public forks, and comments on other people's repositories are all publicly attributed to the operator.
  Prepare the work locally and present it for review; the operator says when each item is published, one item at a time.
  The gate is third-party visibility: the operator's own repositories are covered by the standing rulings below.
  Detail: `docs/operations/agent-teams.md#publication-to-third-parties`.
- **Type the fields of every `op item create`.**
  A bare `field=value` defaults to **concealed**, so mark non-secret fields (emails, IDs, UUIDs, hostnames) as `field[text]=value` and keep only actual secrets concealed.

### Apply and merge safety

- **Apply targets assert the kubectl context first** (`check-context` / `check-vps-context`).
  Never bypass them.
- **Deploy, then merge.**
  Apply a PR branch to the cluster and verify it healthy **before** the PR merges: `master` records what has been successfully deployed, never intent.
  Apply from the branch checkout, confirm the workload is healthy and checks have passed, then the chief of staff merges.
  Never merge-then-apply.
  The gate is workload health, not a backup cycle.
  Documentation changes merge after review and passing checks, by the chief of staff.
  Detail: `docs/operations/apply-workflow.md#deploy-then-merge`.
- **Read a PR's status checks before merging it, and treat a check that has not reported as a refusal.**
  Read them with `gh pr view <n> --repo mnbf9rca/kubernetes_config --json statusCheckRollup`.
  A `PENDING` or failing check, Renovate's `renovate/stability-days` included, means the pull request is not this session's work: leave it open and say so at the close.
  Deploy-then-merge does not override this.
  The repository accepts squash merges only: `gh pr merge <n> --squash --delete-branch`.
  See `docs/operations/estate-updates.md#status-checks-and-the-image-workflows`.
- **Rebase a branch onto a freshly fetched `origin/master` before every commit to it, not only before an apply.**
  A stale branch is a revert of everything merged since it was cut, documentation-only branches included.
  Read this before you commit and again before you merge:

      git fetch origin && git diff --stat origin/master..HEAD

  The fetch is half the check.
  The diff must name only the files that branch exists to change; any other file is a revert until proven otherwise.
  Detail: `docs/operations/apply-workflow.md#rebase-before-every-commit`.
- **Concurrent deployed-but-unmerged branches are last-apply-wins on shared files.**
  An apply reconciles the whole rendered tree, so it silently resets another branch's deployed change.
  Before **any** apply: `git fetch origin`, rebase onto `origin/master`, **and** check the open pull requests for another that is deployed and touches the same files.
  Read the list `make diff-<cluster>` names first, and treat a resource the branch never touched as a revert until proven otherwise.
  Detail: `docs/operations/apply-workflow.md#concurrent-deployed-but-unmerged-branches-are-last-apply-wins`.
- **`ENVSUBST_VARS` is an explicit allowlist, passed single-quoted.**
  Never call envsubst without one.
  Detail: `docs/operations/apply-workflow.md#the-envsubst-allowlist`.
- **Adding a secret means four edits:** the `op://` line in `.env.tpl`, the name in `ENVSUBST_VAR_NAMES`, the name in `REQUIRED_VARS`, and the `${VAR}` placeholder in the manifest; use the `VPS_*` lists for VPS vars.
  A name missing from `ENVSUBST_VAR_NAMES` is caught **at apply time only**, so a diff can look clean while the apply refuses.
  No `direnv reload` is needed for a value; reload only after changing `OP_SERVICE_ACCOUNT_TOKEN` itself.
  Detail: `docs/operations/apply-workflow.md#adding-a-secret-is-four-edits-not-three`.
- **Multi-line secrets can't go through envsubst.**
  Use a dedicated `make <service>-secret` target; `make create-jotta-secret` is the canonical pattern.
  1Password *document* items need `op document get`, not `op read`.
  Detail: `docs/operations/apply-workflow.md#multi-line-secrets-bypass-envsubst`.
- **`configured` rather than `unchanged` from `make apply-homelab` is not drift** whenever the resource is absent from the immediately-preceding diff and a re-run diff is empty.
  Apply that rule, not a membership test.
  Detail: `docs/operations/apply-workflow.md#configured-is-not-drift`.

### Agents and the operator

- Agents may send recordings or code they need to their own hosted models unless explicitly prohibited. Never send secrets.
- **Agent work happens in an isolated git worktree, never in the main checkout** (operator ruling, 2026-08-27).
  **Create the worktree with your harness's own worktree tool, and never with a hand-run `git worktree add`** (operator ruling, 2026-11-15).
  The only two permitted places are `.claude/worktrees/<name>` (Claude Code's `EnterWorktree`) and `~/.codex/worktrees/` (Codex): never `/tmp`, a scratch directory, a sibling of the checkout or any other path.
  **Whoever opened a worktree removes it when its pull request merges or the work is abandoned**: run `git worktree remove <path>`, then delete the branch.
  The main checkout is shared, so run `git branch --show-current` and confirm it before you commit.
  Detail: `docs/operations/agent-teams.md#worktrees`.
- **Use three seats for multi-agent work: chief of staff, builder and reviewer.**
  Any request that names a subagent, Codex, a reviewer or multi-agent work is routed through those three seats.
  **Read `docs/operations/agent-teams.md` before dispatching any agent or subagent.**
  The chief of staff interprets the operator's intent and replays its reading in a few plain sentences; it never passes the operator's words on verbatim, and never narrows a general remark to the single instance in front of it.
  It dispatches nothing until the operator has agreed the brief; a question, a sketch or a correction is not agreement.
  **An explicit instruction to dispatch is the agreement**: write the brief, send it, then tell the operator what was sent.
  The chief of staff does not read inventories, diffs or cluster state itself.
  Pass handovers as file paths under `.superpowers/sdd/<plan>/`, never pasted output.
  Run every step your credentials and tools allow; ask the operator only for private-vault access, browser sign-in or publication approval not already granted by a standing ruling.
  Documentation-only work takes the light path: no written brief, no reviewer round and no report.
  Detail: `docs/operations/agent-teams.md#dispatch-rules-for-the-chief-of-staff`.
- **A message to the operator answers "what do I need to know or do", in plain English, and nothing else.**
  Apply this to every operator-facing channel.
  Lead with the verdict, then the items that need the operator (what happened, why it matters, what to do), then what changed, then one line on whether the agent could do its job.
  Working state, ids, codes and hedges stay in the agent's ledger or log; turn a value into its meaning before it leaves.
  No jargon, no codes, no invented terms.
- **Anything that asks the operator to act follows Simplified Technical English rules.**
  One instruction per sentence, at most 20 words, imperative and active, every term defined.
  Use absolute paths for every file named in a message to the operator (operator ruling, 2026-09-20).
  Detail for both rules: `docs/operations/agent-teams.md#messages-to-the-operator`.
- **API cost is capped at the vendor, never in agent code.**
  Do not add call counts, token allowances, daily budgets, fetch quotas or reservations to bound spend, in a spec, a plan, a review finding or code.
  The only limits an agent may add are operational: a generous timeout or size bound that applies to one run only and says so in the job's output when it fires.
- **An agent must not disable or descope a product feature in the operator's name.**
  Present what it does and its cost, then let the operator choose whether to enable it.
- **An operator ruling beats a review finding.**
  Harvest the finding's fixes into the chosen design, and state the contradiction in one sentence only.
- **New machinery earns its place or it does not ship.**
  A resource, a probe, a check or a verification step is justified only if it (a) serves the application, (b) protects against lockout or data loss, or (c) feeds detection machinery that already exists.
  Rigour is calibrated to the stakes, and this is a homelab, not a Mars rover: drop soaks and staged rollouts, and fix forward.
  A runbook an agent executes is simple steps plus latent sharp edges, and nothing else.
  A design review needs a seat whose only brief is deletion; the spec or plan's own author cannot fill it.
  Detail for the rules in these four bullets: `docs/operations/agent-teams.md#design-and-scope-rules`.
- **Keep project, cluster, account and infrastructure knowledge in shared docs and operator preferences and rulings here.** Never store either in private agent memory. Add a pointer here only when a rule changes how an agent edits the repository.
- **Markdown is not hard-wrapped** (operator ruling, 2026-08-27).
  Write one line per sentence, or per paragraph where a paragraph is one thought.
  Files that ship to a machine and are read with `cat` or `less` keep their roughly 80-column wrapping; no Markdown file is in that set.
  GitHub pull request bodies and comments take one line per paragraph.
- **Leave the whole file better than you found it.**
  When you edit a document, run a prose-quality pass over all of it, and pass that instruction on to any subagent you give documentation work.
- **2026-12-19 operator ruling.** Document design, decisions, procedures and hazards. Give the lookup instead of live values.
- **2026-12-19 operator ruling.** Agents own their live profiles. Document operator rulings, contracts and infrastructure. Treat agent-owned copies here as dated snapshots. See [ownership boundaries](docs/operations/agent-teams.md#documentation-rules).

## Clusters at a glance

| | Homelab | VPS |
|---|---|---|
| kubectl context | `cynexia-homelab` | `cynexia-vps` |
| Omni cluster name | `homelab` | `vps` |
| Domain | `*.cynexia.net` (Route53) | `*.cynexia.com` (Cloudflare) |
| Exposure | Private for `*.cynexia.net`; the shared `*.cynexia.com` cloudflared tunnel runs in the `cloudflared` namespace | Public, through the `cynexia-vps` cloudflared tunnel + Cloudflare Access |
| Ingress | Traefik hostNetwork DaemonSet + cert-manager wildcard | cloudflared only (no Traefik, no cert-manager) |
| Apply | `make apply-homelab` | `make apply-vps` |

The two domains are unrelated zones on different providers.
Don't cross them.

## Standing operator rulings (2026-12-12)

- **Push and open pull requests without asking.** Publishing code or documentation to the operator's own repositories has standing approval, including `mnbf9rca/kubernetes_config`.
- **Low-stakes acceptance tests need no advance question.** A test email to the operator, one harmless Home Assistant write by Hal, and a reviewer's local test card are authorized examples. Choose a harmless test using your judgment.
- **Use what the operator has already settled.** When a reasonable reading of an earlier answer resolves a question, decide, record the decision and say what you decided instead of asking again.
- **The chief of staff merges.** Once a change is deployed and verified, or reviewed if documentation-only, and every required check has passed, the chief of staff merges its pull request. Do not ask the operator to merge. Pending, missing or failing required checks still block merge.
- **Data movement between the operator's own machines needs no approval or question.** This includes this Mac, the Hermes VM and the clusters, and includes backup data, database copies, hashes and manifests. Choose local or remote verification as appropriate and remove disposable copies afterward.

## File Conventions

- Each service is **one YAML file** under `homelab/workloads/` (or `vps/workloads/`) containing its Deployment, Service, Ingress and PVCs separated by `---`; keep all of a service's resources in that file.
- **Every resource declares its own `namespace:` explicitly.**
  Do NOT add a top-level `namespace:` to `homelab/workloads/kustomization.yaml` — it would rewrite the namespace on every resource and break services that live outside `downloads` (for example jottacloud-backup).
- Every floating container, init containers included, uses effective `imagePullPolicy: Always`; non-`latest` tags need it explicitly, including Jobs and CronJobs without keel.
- On a keel-annotated workload, spell every image exactly as keel writes it back: `library/<name>:<tag>` for a Docker Hub official image, no `docker.io/` prefix, and always a tag. Mechanism: [homelab operational gotchas](docs/operations/homelab.md#operational-gotchas).
- Every Deployment with auto-updates carries the full keel annotation set:
  ```yaml
  keel.sh/policy: force
  keel.sh/match-tag: "true"   # REQUIRED — without this keel silently downgrades :latest
  keel.sh/trigger: poll
  keel.sh/pollSchedule: "@every 6h"
  ```
- Every new browser-facing service on either cluster gets a Homepage card in the same change, with a group, name, URL and icon; removing a service removes its card. Use its public `*.cynexia.net` or `*.cynexia.com` name when one exists, otherwise its reserved IP. Never use a `lan.cynexia.net` name in a card because Tailscale clients do not resolve it.
- NFS PVs and their PVCs live in the same service file as the workload that uses them.
- Services use `PUID=1999` / `PGID=1999` for file ownership on shared media.
- Linuxserver (Alpine-based) Deployments set `dnsPolicy: None` with `dnsConfig.nameservers: ["8.8.8.8", "8.8.4.4"]` — the default DNS policy doesn't resolve reliably for them.
- Ingresses need no `tls:` block: Traefik serves the wildcard cert as its default.
- For new `hostPath`/`hostNetwork` workloads: elevate their namespace to PSA `privileged` in the cluster's `bootstrap/namespaces.yaml`.
  The cluster-wide enforce level is `baseline`.
- Prefer `kubectl exec deployment/<name> -- sh -c '...'` plus `rollout restart` for in-container file tweaks rather than spinning up a helper pod.

## When Editing

- **Every workload on both clusters floats unless no floating channel exists.**
  Use the full keel annotation set on floating Deployments, DaemonSets and StatefulSets, including keel itself on `latest`.
  Numeric streams such as `2`, `v3`, `pg17`, `16-alpine`, `17-alpine` and `3-alpine` are floating channels.
  Omit keel annotations from Jobs and CronJobs.
  The only repo-owned runtime image pin is `alpine/k8s`.
  Talos, Kubernetes and homelab remote-base bundles remain interactive updates through `/update-estate`.
- **Every pinned image in both clusters is inside Renovate's scope, and keeping it that way is a standing obligation.**
  `make check-renovate-scope` hard-fails a pinned image no file in the same cluster's tree puts in scope, an incomplete keel annotation set, and a floating tag with no keel outside a Job or CronJob.
  In scope is not the same as watched: never read a passing guard as evidence that a bump would arrive, and open the dependency dashboard's lookup-warning block when `update-watch` pushes `verdict=renovate-lookup-failed`.
- **`pinDigests` is on at the top level and off on the keel-managed trees, and that split is load-bearing.**
  Never merge a "Pin Docker digests" proposal against an image keel owns; extend the `pinDigests: false` `packageRule` when adding a floating workload outside `homelab/**/*.yaml` and `vps/**/*.yaml`.
  Detail for these three rules: `docs/operations/estate-updates.md#renovate-scope-and-digest-pinning`.
- **An image tag is not always the whole version. Ask what the image installed into the data.**
  When a stateful image moves, compare the version the data claims (a PostgreSQL extension's `pg_extension` entry, an on-disk schema) with the image, and read the vendor's own manifests before acting.
  Detail: `docs/operations/estate-updates.md#an-image-tag-is-not-always-the-whole-version`.
- **Probes: readiness on every long-running container that serves traffic; liveness only where that probe can actually detect the failure *and* a restart is a safe remedy.**
  **Always set `timeoutSeconds`.**
  **Probe the data plane, not a control-plane health endpoint.**
  **Read the endpoint's handler at source before wiring any probe to it.**
  **Never probe a sidecar at all**, backup/quiesce container and single-consumer cache alike; detect a backup fault at the artifact instead.
  Detail: `docs/operations/monitoring.md#probe-policy`.
- **Scheduled work gets a dead-man's-switch, not a probe.**
  Every CronJob sets `timeZone: "UTC"` and `activeDeadlineSeconds`, plus `startingDeadlineSeconds` where a missed window must be retried rather than dropped.
  **New scheduled work drives an uptime-kuma PUSH monitor, not a healthchecks.io check.**
  The default contract is **`up` on exit 0 and `down` otherwise**; there is **no `/start` equivalent** and none may be invented.
  `ingest-freshness`, `update-watch` and `jottacloud-backup` deliberately push nothing on some runs, and that must not change.
  Never write the monitor count into this file.
  Detail: `docs/operations/monitoring.md#the-push-contract-for-new-scheduled-work`.
- **A ping body and a heartbeat message are both disclosure channels, and one rule set covers both.**
  Each carries a short `key=value` summary (a verdict first, printable ASCII), and **never a command's output**.
  Emit a count, an age, a size, a path built from a literal glob, or a verdict from a fixed enum.
  A kuma `msg` is one line, cut at 200 characters; the full detail goes to the pod log.
  `make check-ping-bodies` enforces it and recognises a sink by function name (`emit`, `say_err`, `fatal`; `hc_emit`, `hc_summary`), so keep those names.
  Detail: `docs/operations/monitoring.md#ping-bodies-and-heartbeat-messages`.
- **One-shot `Job`s must set `ttlSecondsAfterFinished`.**
  A completed Job without it makes the next apply that changes it fail quietly with `field is immutable`.
  `make check-job-ttl` enforces it in the `diff-*`/`apply-*` preflight; Jobs generated by a CronJob are exempt.
  Keep the render-based guards (`check-job-ttl`, `check-script-lint`, `check-renovate-scope`) on the public half of the preflight split only.
- **A deliberate copy of a file across the two clusters must be enforced, not just commented.**
  Edit both `keel-fresh` copies (`homelab/ops/`, `vps/ops/`) together; genuinely per-cluster behaviour means a new rule in `make check-keel-fresh-parity`, in the same commit, with its reason, bounded to comment lines plus the line it names.
  The guard has no per-cluster half, so a divergence blocks both clusters.
- **Logic lives in a script file, never in an inline YAML string.**
  Anything with branching, parsing or loops goes in a real file under a `scripts/` path and reaches the cluster through a `configMapGenerator`.
  Set `namespace:` on the generator entry and leave the content-hash suffix ON.
  Short straight-line `sh`/`kubectl` still belongs inline.
- **A generated script must never name an `ENVSUBST_VAR_NAMES` variable**, in the bare `$NAME` form or the `${NAME}` form: envsubst rewrites it and publishes the value inside a ConfigMap.
  Give the container a differently named env var and use that name; do not share one restic-touching script between the two clusters.
  `make check-script-substitution` is the guard.
- **Every script is linted from the render, as POSIX `sh`.**
  Never "fix" a `make check-script-lint` finding by switching to `-s bash`; if a warning is genuinely wrong add a narrow `# shellcheck disable=SCxxxx` **with a stated reason**.
  Detail for these guard rules: `docs/operations/apply-workflow.md#guard-rules-for-manifests-and-scripts`; for lint, `docs/operations/apply-workflow.md#check-script-lint-linting-what-the-cluster-actually-runs`.
- **Update Hermes as one application, including core, the gateway Webapp, bundled dashboard and plugins.**
  Use upstream `hermes update` for core; do not advance core with a raw git pull.
  Update every non-bundled plugin through `hermes plugins update`, accepting only a safe scan verdict and verifying every affected profile.
  `make check-vm-scripts` guards `hermes-vm/scripts/` and `nut-pi/scripts/` and runs in **no** preflight: run it by hand after touching machine scripts, and before copying them to their host.
  Detail: `docs/operations/hermes-vm.md#application-updates`.
- **A new InfluxDB bucket in the `health` namespace means three edits, not one:** create it (a `make health-influx-*-bootstrap` target), add it to the `for B in ...` list in `homelab/health/scripts/influx-export-lp.sh`, **and** raise `LP_EXPECTED` in `homelab/health/scripts/influx-backup.sh`.
  Bootstrap before applying.
  Detail: `docs/operations/homelab-health.md#influxdb-bootstrap`.

## Documentation

| Document under `docs/operations/` | Covers |
|---|---|
| `omni-access.md` | **Start here on a new machine.** Bootstrapping omnictl/kubectl/talosctl |
| `apply-workflow.md` | Secret pipeline, Makefile targets and guards, branch and merge discipline, secret tiers, Talos patches |
| `homelab.md` | Homelab cluster: platform, workloads, storage, Ente export and restore, network, DNS, operational gotchas |
| `homelab-health.md` | The `health` namespace: ingest pipeline, InfluxDB bootstrap, backups/restore, Garmin re-auth |
| `vps.md` | VPS cluster: shape, workloads, Cloudflare tunnel/Access, DB decisions, backups |
| `monitoring.md` | How failures get noticed: triage, probes, CronJob deadlines, backup gates, push monitors, disclosure rules |
| `uptime-kuma.md` | Monitor standards, UI and database access, Cloudflare Access bypass |
| `hindsight.md` | The `hindsight` namespace: memory backend for the Hermes profiles, upgrade and restore runbooks |
| `estate-updates.md` | Updates, checks, image delivery and live version queries |
| `hermes-vm.md` | The Hermes VM: application updates, install, docker sandboxes, profiles, security reviewer |
| `hal-daily-check.md` | Hal's 09:00 house check |
| `safer-web-reader.md` | The quarantined web-reader profile and its broker |
| `github-mirror.md` | GitHub mirrors and JSON exports, restore and cutover runbooks |
| `home-assistant.md` | Agent access, voice rulings and capture |
| `ha-databricks-export.md` | One-off sensor-history export to Databricks |
| `agent-teams.md` | **Read before dispatching any agent or subagent.** Seats, dispatch, worktrees, loop limits, escalation, design rules, operator messages, Herdr commands |
| `adsb-pi.md` | The ADS-B feeder Pi |
| `nut-pi.md` | The NUT UPS Pi |
| `plant-display.md` | The plant-watering picture on the three e-ink screens |

Fuller descriptions: `docs/README.md`.

## Repo Layout

```
kubernetes_config/
├── .envrc, .env.tpl      # direnv entrypoint; op-template of VAR=op://... lines (no secret values)
├── Makefile              # build/diff/apply per cluster, guards, secret and bootstrap helpers
├── renovate.json         # scoped to both clusters
├── secrets-to-rotate.md  # honesty box (identifiers only)
├── docs/                 # operational documentation (docs/superpowers/ is gitignored, local-only)
├── .github/workflows/    # signed image builds: InfluxDB MCP, Ente export, reviewer sandbox
├── homelab/              # Talos homelab cluster: talos/ bootstrap/ workloads/ secrets/ ente-image/ health/ ops/ hindsight/ backup/
├── vps/                  # Hetzner Talos cluster, same sub-layout
├── hermes-vm/            # operator infrastructure and reviewed profile components
├── nut-pi/               # canonical NUT Pi configuration and scripts
├── scripts/              # repo-level helpers, the check-* guards, reauth.sh
├── legacy-microk8s/      # frozen reference copies of the old microk8s manifests
└── no_longer_used/       # retired manifests kept for reference
```

Annotated tree: `docs/README.md#repo-layout`.

`legacy-microk8s/` and `no_longer_used/` are **frozen reference only** — do not add new files to either.
