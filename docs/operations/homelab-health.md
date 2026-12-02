# Health namespace

Personal health-data pipeline in the homelab cluster: Apple Health, Garmin and Withings → InfluxDB → Grafana Cloud, plus a Claude MCP connector.
Grafana Cloud queries this InfluxDB through the PDC agent; see [Grafana Cloud over Private Datasource Connect](#grafana-cloud-over-private-datasource-connect).
It was added in Phase 0/1 as its own `health` namespace.
Manifests live in `homelab/health/`.

The namespace also hosts one workload that is **not** health data: the Cloudflare analytics ingest ([below](#cloudflare-analytics-ingest)).
It shares this InfluxDB rather than standing up a second one — a deliberate trade of infrastructure telemetry living in the same database as personal health data, taken because a second InfluxDB for ~3,500 rows a day is not worth the operational surface.
It stays in its own bucket and its own measurements.

Design docs are in the separate `~/Downloads/git/HealthRecords` repo — `docs/superpowers/specs/2026-07-11-health-platform-vision.md` and `docs/superpowers/specs/2026-07-11-health-records-ingestion-design.md`.
Phase 2 (facade, records store, multi-person registry) is scoped there, not here.

## Image policy

The manifests use floating images, except the backup container's `alpine/k8s` image, which has no suitable floating tag.
The Deployments carry the full keel annotation set.
The nightly InfluxDB backup and line-protocol export are the accepted recovery points for automatic updates.
Restoration can lose changes since the selected backup.

| Workload/container | Configured image |
|---|---|
| InfluxDB | `influxdb:2` |
| Apple Health ingester | `irvinlim/apple-health-ingester:latest` |
| Garmin fetcher | `thisisarpanghosh/garmin-fetch-data:latest` |
| PDC agent | `grafana/pdc-agent:latest` |
| InfluxDB MCP | `ghcr.io/mnbf9rca/influxdb-mcp-server:stable` |
| Cloudflare analytics and Withings CronJobs | `python:latest` |
| Freshness CronJob | `curlimages/curl:latest` |
| Backup init container | `busybox:latest` |
| Backup container | `alpine/k8s:1.36.2`, with its existing digest |

Every moved runtime uses `imagePullPolicy: Always`, including CronJob and init containers.
CronJobs need no keel annotations because each run pulls its image.

The MCP image is built from this repository's own inputs.
Renovate proposes changes to `homelab/health/mcp/`; the pull request builds and signs the image, and the merge promotes it to `stable`.
Keel delivers that image within its six-hour poll interval.
The `influxdb-mcp build inputs` group retains automerge after its checks and stability wait.
Renovate watches the remaining `alpine/k8s` pin and excludes floating runtime images from digest pinning.

`namespaces.yaml` marks `health` as Pod Security Admission (PSA) `baseline` (nothing here needs hostPath/hostNetwork), but every workload already trips `restricted`-level PSA warnings — a hardening pass to `restricted` is a queued follow-up.

### Runtime choices

The Garmin `latest` channel includes the main-branch fix for the `client.profile` failure in release `v0.5.0`.

- **`apple-health-ingester` memory limit is 1Gi**, not the original 256Mi: large Health Auto Export batch exports OOMKilled it at 256Mi.
- **`influx-backup` keeps `alpine/k8s:1.36.2` and its digest.**
  There is no suitable floating tag for this runtime.
  The image supplies kubectl, a shell and the heartbeat tools; Renovate proposes its updates.

## Ingress

The health, proxy and Hermes routes discussed here use the [shared homelab Cloudflare tunnel](homelab.md#shared-cloudflare-tunnel).
The connector and its credentials live in the `cloudflared` namespace.

`proxy.cynexia.com` is the only **TCP** origin in the ingress block — `tcp://tinyproxy.proxy.svc.cluster.local:8888`, not an HTTP service — and, like `mcp.cynexia.com`, it has an origin that authenticates nobody.
The whole gate is its Access application, `homelab-proxy`, which carries one app-scoped Service Auth policy and nothing else: deleting or disabling that application publishes an open forward proxy on the operator's home connection rather than closing the path.

`hermes.cynexia.com`, `hermes-app.cynexia.com` and `hermes-web.cynexia.com` are the three off-cluster origins on this tunnel: cloudflared proxies all three to the hermes VM on the LAN, not to a cluster Service.
The Access app (`hermes`) attaches two reusable policies: `service-auth-monitoring`, the `non_identity` policy holding the `Uptime` service token that lets the uptime-kuma monitor through, and `allow_cynexia_com`, which requires `email_domain: cynexia.com`.
It carried IP bypass policies until August 25, 2026; see [MCP behind Cloudflare Access](#mcp-behind-cloudflare-access).
The `hermes-app` Access app is separate: a Service Auth policy holding the Hermex token, plus the same `allow_cynexia_com` policy for browsers.
The `hermes-web` Access app holds only `allow_cynexia_com`, with no Service Auth policy, so no service token passes it.
The dashboard runs its own mandatory login behind that (basic auth, forced by its non-loopback bind), so Access is defense in depth, not the only gate — but the Access gate still **fails open** like mcp's does, and the same post-rebuild rule applies.
Hermes Desktop's remote-attach cannot pass Access's browser login (no custom-header support upstream); it uses the tailnet path (`http://hermes.cynexia.net:9119` via the OPNsense subnet route) instead.

`hermes-app.cynexia.com` fronts a **different service on the same VM** — `hermes-webui` on port 8787, which the Hermex iOS app talks to.
Its own Access app, `hermes-app`, deliberately does **not** reuse the `hermes` app's policy set:

- **Service Auth (`non_identity`), not `bypass`, for the token.**
  A bypass policy keyed on a service token means "no authentication for anyone matching this rule" — Access forwards the request without validating the token and without an identity in the audit log.
  Service Auth verifies the `CF-Access-Client-Id`/`CF-Access-Client-Secret` pair, mints a `CF_Authorization` JWT and logs the token as the actor.
  That buys revocation that actually works, an attributable audit trail, and a clean 401 instead of an SSO redirect a native client cannot complete.
  The cost is that the token headers must be on **every** request including the first `GET /health`; Hermex is built for exactly that, taking custom headers on the connect screen before the first probe.
- **No IP bypass, neither the home address nor the VPS.**
  The VPS one is wrong outright — nothing there calls the WebUI.
  The home one is the tempting mistake: Hermex sends the token on every network, so a home bypass buys the app nothing, while creating a silently divergent path where it works on home WiFi with a broken or revoked token and fails the moment the phone moves onto cellular.
  That is the worst failure shape for a mobile client — a misconfiguration that only appears away from where it can be debugged.
- `options_preflight_bypass` is on, because an unadorned CORS preflight carries no token headers and Service Auth would reject it at the edge.

That gate is load-bearing in a way the dashboard's is not: hermes-webui serves `/share`, `/share/*`, `/api/share/*` and `/static/*` with no authentication of its own, so "the WebUI's password is the second gate" holds for the app but not for every path.
The VM-side unit and security posture are in [homelab.md](homelab.md#hermes-webui-on-the-vm).
Updates cover core, bundled dashboard and external stable WebUI through [the Hermes runbook](hermes-vm.md#application-updates); recovery is in [Rollback](hermes-vm.md#rollback).

Each Access application **fails open** if deleted.
After a Cloudflare rebuild, verify that each hostname challenges an unauthenticated client.

Two pieces of VM-side state make the dashboard work behind the tunnel (on `hermes.cynexia.net`, login `ssh hermes@…`; `~/.local/bin` is not on the non-login PATH, so run `hermes` through an interactive shell or by full path):

- `dashboard.public_url: https://hermes.cynexia.com` in `~/.hermes/config.yaml`.
- `Environment=FORWARDED_ALLOW_IPS=*` in the `hermes-dashboard` systemd user unit. cloudflared runs off-host, so uvicorn must be told to trust `X-Forwarded-*` headers or cookies lose their `Secure` flag.
  The wildcard means any LAN client can spoof forwarded headers (they feed the login rate-limiter and audit log); accepted — tighten to the cluster egress IP if it matters.

`.bak-hermes-tunnel` copies of both edited files sit beside the originals.
Hermes registers MCP OAuth clients with callbacks at `https://hermes.cynexia.com/api/mcp/oauth/callback/<server>`, which is why that wildcard sits in the dynamic client registration (DCR) allowlist below.

**Hermes profiles are fully isolated homes.**
Each profile (for example `~/.hermes/profiles/emh/`) has its own `mcp-tokens/` directory, so MCP auth is per-profile: a new profile inherits nothing from the main profile's `~/.hermes/mcp-tokens/` and re-runs dynamic client registration from scratch.
To re-authenticate a profile's MCP servers, use the **web dashboard** (`https://hermes.cynexia.com` with the profile selected) — never the Desktop app.
The desktop/TUI gateway flow binds an ephemeral loopback callback listener **on the VM**, which a browser on a remote machine can never deliver a callback to; the dashboard flow uses the public callback `https://hermes.cynexia.com/api/mcp/oauth/callback/<Server>`, which the Managed OAuth DCR allowlist already covers.
A failed or abandoned dashboard OAuth attempt blocks retries with HTTP 409 `MCP OAuth for '<name>' is already in progress`.
That stale flow is in-memory only and self-expires after 15 minutes (`_MCP_DASHBOARD_OAUTH_TTL`); `systemctl --user restart hermes-dashboard` on the VM clears it immediately.

`grafana.cynexia.com` was on this tunnel from September 2, 2026 until September 6, 2026, when the self-hosted Grafana was removed.
Grafana Cloud serves the dashboards now, so no cluster Service backs that hostname.
The Cloudflare Access application `grafana` and the DNS record are retired by hand; the tunnel rule and the private Traefik hostname `grafana-health.cynexia.net` are gone.

## MCP behind Cloudflare Access

Since 2026-08-22 the InfluxDB MCP server is a plain single-container Deployment + Service (`influxdb-mcp`, port 3000) and **auth lives entirely at the Cloudflare edge**: an Access app on `mcp.cynexia.com` with Managed OAuth — RFC 8414/9728 metadata served by Access, dynamic client registration enabled, 15m access tokens against a 336h (2-week) grant session.
The app's only policy is `allow_cynexia_com`, which requires `email_domain: cynexia.com`.
Identity providers (account state as of 2026-08-23): the app accepts all of the account's identity providers (`allowed_idps: []` means "all"); the account has exactly two — one-time PIN and Cloudflare — and the `allow_cynexia_com` policy lists both as login methods.

Dynamic client registration is gated by a **redirect-URI allowlist** (`oauth_configuration.dynamic_client_registration.allowed_uris` on the Access app).
A client whose callback is not listed gets `400 invalid_client_metadata: "redirect_uri is not allowed by the account configuration"` at registration — this is what blocked the Hermes agent until 2026-08-22.
As of 2026-08-23 the list holds Claude's two callbacks (`https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`) and `https://hermes.cynexia.com/api/mcp/oauth/callback/*` (a trailing `/*` wildcards sub-paths); localhost and loopback clients are allow-any.
**Every new MCP client host needs its callback added**, by a GET-then-full-PUT of the app.
Like everything else about this app, the list is account-side state this repo cannot restore: re-creating the Access app means re-entering it.
This setup replaced the Pomerium proxy (daily re-auth from its 14h session expiry; DCR disabled, locking out non-allowlisted MCP clients).
The retired Google OAuth client is kept until 2026-08-29 as a fallback; delete it after that if nothing has needed it.

**An IP-bypass Access policy on a Managed OAuth app silently breaks OAuth bootstrap** for every client egressing from that IP: the MCP SDK only starts an OAuth flow when it receives a 401 challenge, and a bypassed request reaches the origin with 200, so no flow ever starts.
Clients that already hold tokens keep working — token refresh goes directly to `cynexia.cloudflareaccess.com`'s token endpoint, which the bypass never touches — so the failure appears only for **fresh** token stores.
The observed symptom (Hermes, new profile, 2026-08-23): "The server responded, but no OAuth token was obtained — this provider may require a manually-registered OAuth client."

The first fix, applied 2026-08-23, split the shared reusable bypass policy ("bypass from home or access token or hetzner", id `110997f7`) into a Hetzner half and a home half, leaving the other eight apps' behavior unchanged.

**Both halves are now gone.**
On August 25, 2026 the Access estate was simplified: "bypass from home" and "bypass from hetzner or service token" were detached from all eight apps and deleted, along with four other reusable policies and two service tokens.
No application is open to an IP any more.
Interactive access is `allow_cynexia_com` everywhere; the four monitored VPS apps additionally carry `service-auth-monitoring`, a `non_identity` policy holding the `Uptime` service token.
See [uptime-kuma.md](uptime-kuma.md#the-cloudflare-access-trap).

The Access application for `mcp.cynexia.com` is named `health-data-mcp`, and it carries **no bypass policy at all** — only `allow_cynexia_com`.
This is deliberate, for two reasons: every vantage, including home and the VPS, gets the 401 that bootstraps MCP OAuth, and the `Data MCP` uptime-kuma monitor's pinned `["401"]` stays truthful when probing from the VPS's Hetzner IP.
**Do not attach any bypass policy, or any service-token policy, to this app.**

The origin is authless in HTTP mode and does not validate the `Cf-Access-Jwt-Assertion` header Access injects — accepted deliberately: Pomerium fronted the same authless origin, which ignored its injected identity too.
The tunnel is the only path in from the internet, and Access gates the hostname.

**RESIDUAL RISK — the gate fails OPEN.**
The old gate was committed here and failed closed (no Pomerium → 502).
The new gate is Access dashboard/API state tracked nowhere in this repo: delete or disable the app and cloudflared serves the authless origin raw to the internet, silently — and a rebuild from this repo (`make apply-homelab` + `make route-homelab-dns`) republishes the hostname with no guarantee the app still exists.
After any rollback, rebuild or account-side change, `curl -s -o /dev/null -D - https://mcp.cynexia.com/mcp` must return 401 before the hostname is trusted; the `Data MCP` uptime-kuma monitor is pinned to exactly `["401"]` so a naked origin alarms ([uptime-kuma.md](uptime-kuma.md)).

In-cluster exposure is unchanged in kind from the 2026-08 sidecar era: flannel does not enforce NetworkPolicy, and pod-IP:3000 was already reachable from any pod with the 0.2.0 listener.
The image is built for **`linux/amd64` only**; an arm64 node would fail to pull it.
Version 0.4.0 defaults to loopback, so the Deployment explicitly sets `MCP_HTTP_HOST=0.0.0.0` and `MCP_HTTP_ALLOW_UNAUTHENTICATED=true` for the existing Cloudflare Access boundary.
`MCP_ALLOWED_HOSTS=mcp.cynexia.com` enables Host-header validation before body parsing; an in-cluster pod can spoof that header, so it is not authentication.
Any in-cluster pod can query InfluxDB read-only through it.
Documented in `influxdb-mcp.yaml`.
Reinstate a NetworkPolicy if the CNI is ever swapped to Cilium.

**The `how-to-use-health-data` tool is what reveals the InfluxDB org.**
`query-data` requires an `org` parameter, and no upstream *tool* names it: bucket and org discovery are exposed only as MCP **resources**, which agent frameworks — Hermes included — generally never surface to the model.
That is why the guidance is a tool and not a resource, and it is why re-minting the read token with `--read-orgs` makes `influxdb://orgs` answer correctly without closing the discovery gap.
Nothing was blocked meanwhile either: `query-data` accepts the org **id** as well as the name, and the id is on every bucket in `influxdb://buckets`.
With the org known, agents are self-sufficient through `query-data`: `buckets()` lists the readable buckets, and `import "influxdata/influxdb/schema"` with `schema.measurements(bucket: ...)`, `schema.measurementFieldKeys(...)` and `schema.measurementTagKeys(...)` discovers the schema.
The out-of-band Hermes skill that used to supply the org is deleted: it reached one profile on one VM, and the tool reaches every client.
Server-side improvements (an org default, a list-buckets tool, MCP instructions) are tracked in this repo's issue #47.

### Where the image comes from, and the guidance tool

The Deployment runs `ghcr.io/mnbf9rca/influxdb-mcp-server:stable`, built from `homelab/health/mcp/` by `.github/workflows/influxdb-mcp-image.yml`.

There is **no fork**.
Upstream `idoru/influxdb-mcp-server` 0.4.0 runs its source directly; the package's executable starts the server.
A Node `--import` hook (`hook.mjs`) runs before the package does and patches `McpServer.prototype.connect` to register `how-to-use-health-data` and `flag-suspect-withings-group`, then calls through.
The upstream package is unmodified and installed by `npm ci` from a committed lockfile: the exact `0.4.0` pin fixes one package, and the lockfile fixes its dependencies, including the SDK the hook patches.

The pull-request job builds the image, runs it over stdio, asserts both tools are in `tools/list` and checks invalid group-ID rejection before it pushes and signs `sha-<head sha>`.
This does not test the production HTTP bind, Host settings or authenticated Cloudflare path; deployment verification checks that path separately.

**The guide is not in the image.**
`homelab/health/scripts/health-data-guide.md` reaches the pod through its own `configMapGenerator` entry, mounted read-only at `/guide`, with `GUIDE_PATH=/guide/health-data-guide.md` in the container's environment.
The server reads that file **on every call**.
Three consequences, all wanted: a guidance edit needs no image rebuild, the ConfigMap's content-hash suffix rolls the Deployment so the mounted copy is never stale, and a wrong path fails one tool call with a readable error instead of wedging the server at boot.

**A tool, not a resource and not a prompt.**
The claude.ai connector never shows resources to the model and its prompts are broken; ChatGPT reads tools.
A tool is the only surface every client sees.
That is the same argument that explains why re-minting the read token made `influxdb://orgs` correct without closing the discovery issue behind it: `influxdb://orgs` is a resource, and most agent frameworks never surface one.

**Delivery is keel's.**
Merging a Renovate pull request against `homelab/health/mcp/` renders no manifest: the PR builds and signs the image, the merge promotes its digest to `stable`, and keel rolls it within six hours.
The Deployment uses `imagePullPolicy: Always`, so each replacement resolves `stable` rather than reusing the node's cached tag.
Without that policy, successful promotions and keel rollouts can keep serving an old image; this left the MCP pod on 0.2.0 while `stable` named 0.4.0.
There is no apply step for that change, and looking for one is the mistake this paragraph exists to prevent.

Before a manifest deployment, record the serving image digest as the rollback artifact.
An `Always` pull refreshes the cached `stable` reference, so reverting the manifest alone cannot guarantee the previous image.
For an emergency rollback, use the captured digest with its four conflicting keel annotations removed.
Run the normal diff/apply targets.
Verify readiness, the public connector and Access's unauthenticated 401 before trusting the rollback.

**Nothing builds outside a pull request.**
The merge run resolves `sha-<head sha>` to a digest, verifies the signature on that digest and points `stable` at it with `crane tag` — it builds nothing and signs nothing, so what `stable` delivers is bit-for-bit what was reviewed.
There is no `push:` trigger either, so a direct push to master promotes nothing at all and does so silently, because no run happens.

**The `influxdb-mcp build inputs` group automerges**, so a routine bump normally has no human step: Renovate merges it once its three required checks — `changes`, `lint` and `build` — and the repository's three-day `minimumReleaseAge` wait have passed.
A failed automerge is therefore what you see rather than a green one: **an open Renovate pull request carrying a red check**, waiting for a person.

An upstream pull request adding a generic `GUIDE_PATH`-driven tool to the server itself is drafted and **not sent**; it needs the operator's approval before it is published anywhere.
If it ever lands, the hook and this image both go and the Deployment returns to an upstream image with one environment variable.

## InfluxDB bootstrap

One target creates a bucket and mints its ingest token:

```bash
make health-influx-bucket-bootstrap BUCKET=sleep
```

Run it in a plain terminal. InfluxDB 2.9 hash-stores tokens server-side, so **the printed value is the only copy, ever**, and a token printed in an agent session lands in that transcript and must then be rotated under the `secrets-to-rotate.md` rule.

Token extraction uses `--json | jq -r .token`, not `--hide-headers` plus awk column parsing: the multi-word `-d` description strings shift awk's column and it silently captures a description fragment instead of the token. `jq` is therefore a hard dependency and is asserted by `make check-tools`.

Three choices the target makes, which its comment no longer has room for:

- **Retention is `-r 0`, infinite.** These buckets exist to outlive the source they copy from — Cloudflare's 31-day edge analytics window is the sharpest case — so expiring the copy would defeat the pipeline.
- **The ingest token reads as well as writes.** Each polling job reads its progress from its own bucket before writing: Cloudflare uses commit markers and Withings uses measurement timestamps. The Apple ingester is the exception and no flow re-mints it. The `withings_flags` token also reads and writes its queue, shared only by MCP and ingest.
- **The shared read token is not touched.** It reads every bucket in the organization, present and future, so a new bucket is visible to Grafana Cloud and the MCP connector with no re-mint.

**A new bucket is three edits, not one.** Create it with the target, add its name to the explicit `for B in ...` list in `homelab/health/scripts/influx-export-lp.sh`, and raise `LP_EXPECTED` in `homelab/health/scripts/influx-backup.sh`. A bucket missing from the export list is silently never exported; a bucket in that list that does not exist fails the nightly job by name, so create it **before** the apply that adds it; and a stale `LP_EXPECTED` shows up as a visibly wrong `buckets=n/m` in the `health-influx-backup` heartbeat and nothing worse. Nothing mechanical enforces this rule — the target's last line prints it at the moment it applies.

### The shared read token

Minted once, on September 4, 2026, org-wide:

```bash
influx auth create -o cynexia --read-buckets --read-orgs -d "mcp+grafana read-only (org-wide)"
```

`--read-buckets` takes no id and grants read on **all** organization buckets, present and future; `--read-orgs` grants organization-metadata read, which is what makes the MCP server's `influxdb://orgs` resource answer instead of returning `{"orgs":[]}`.

**After that mint, no bucket addition ever touches this token again.** The three per-bucket bootstrap targets that preceded it existed almost entirely to re-mint it with one more `--read-bucket` id, and they are deleted.

The token it replaced — auth id `114494b86671e000`, the old per-bucket read token — was **deleted on September 4, 2026**, after the new value had been pasted, applied, rolled to the two Deployments and verified. That ordering is the one below, and it is the reason the old auth outlived the new one by a few minutes rather than the other way round.

It has **three** consumers, and each takes the new value a different way.
`influxdb-mcp` is a Deployment and needs a restart.
`homelab/health/ingest-freshness.yaml` is a CronJob and picks the new value up on its next scheduled run.
The Grafana Cloud `InfluxDB-Flux` datasource holds its own copy in `secureJsonData.token`, outside this cluster and outside this repository, so a rotation needs a `PUT /api/datasources/uid/health_influx_flux` as well.

If it is ever replaced, the ordering is not a preference: paste over the existing `op://Homelab/health-influxdb/read-token` field's value (never into a second field — a duplicate label makes `op run` ambiguous and breaks every build, diff and apply target), `make apply-homelab`, restart `influxdb-mcp`, update the Grafana Cloud datasource over the API, verify a Cloud panel and one MCP `query-data` call, and **only then** `influx auth delete` the superseded auth. Deleting first locks Grafana Cloud, the connector and `ingest-freshness` out until the new value has rolled. Replacing the value puts the `health-influxdb` Secret in the next diff, because it renders that placeholder; that one is expected and is not a revert.

| Token | 1Password field | Scope |
|---|---|---|
| Shared read-only | `op://Homelab/health-influxdb/read-token` | read on **all** org buckets, present and future, plus org read |
| Apple ingester | `op://Homelab/health-influxdb/ingester-token` | write-only on `apple_metrics` and `apple_workouts` |
| Cloudflare ingest | `op://Homelab/health-influxdb/cloudflare-token` | read **and** write on `cloudflare` |
| Withings ingest | `op://Homelab/health-influxdb/withings-token` | read **and** write on `withings` |
| Withings flag queue (MCP and ingest) | `op://Homelab/health-influxdb/withings_flags-token` | read **and** write on `withings_flags` only |

**`--read-buckets` covers `_monitoring` and `_tasks` as well.** Those hold InfluxDB's own task and check logs and no user data, and nothing in this estate writes tasks or checks. No action; it is recorded so nobody rediscovers it as a surprise.

### Already done — this is what ran, on the dates it ran

Kept verbatim so it can be replayed if a rebuild ever starts from an **empty** InfluxDB rather than from a restore. The ordinary recovery path is `influx restore` of the nightly native backup, which brings buckets, DBRP mappings and authorization records back together, so none of this is needed after a restore.

```bash
# The shared read token (September 4, 2026). No target and no other committed
# file holds this command; three consumers depend on it.
influx auth create -o cynexia --read-buckets --read-orgs -d "mcp+grafana read-only (org-wide)"

# The Garmin v1-compat mapping and user, at namespace bootstrap. garmin-grafana
# speaks InfluxDB 1.x auth and nothing else.
influx v1 dbrp create --db GarminStats --rp autogen --bucket-id <garmin bucket id> --default
influx v1 auth create --username garmin --password '<op://Homelab/health-influxdb/garmin-v1-password>' \
  --read-bucket <garmin bucket id> --write-bucket <garmin bucket id> -d "garmin-grafana v1-compat"

# The apple ingester token, at namespace bootstrap. WRITE-ONLY over two
# buckets: the single exception to the read-and-write rule, and the one token
# health-influx-bucket-bootstrap cannot mint.
influx auth create -o cynexia --write-bucket <apple_metrics id> --write-bucket <apple_workouts id> \
  -d "apple ingester write-only"
```

Buckets themselves need no record here: `make health-influx-bucket-bootstrap BUCKET=<name>` makes any of the six.

## Backups and restore

The `influx-backup` CronJob runs at 02:30 daily, ahead of the 03:00 restic sweep.
It writes two things:

- a native `influx backup` (14 generations), and
- a per-bucket, 8-day-windowed line-protocol export (60 files, 10 nights at six buckets, gzip), over an **explicit** bucket list: `apple_metrics apple_workouts garmin cloudflare withings withings_flags`

to the `health-dumps` PVC on `local-path`.
It took a third, a copy of the self-hosted Grafana's SQLite database, until September 6, 2026.
Because that PVC lives on the node's SSD, the existing hostPath restic→B2 CronJob picks it up for free — no separate off-cluster wiring needed.

The `withings-tokens` PVC is captured like every other `local-path` PVC, and its token file is an entry in the homelab restic gate's expected set.
A restore is not a recovery path for it: the refresh token rotates every six hours, so a snapshot's copy is dead as soon as a later run refreshes, and the recovery is a `--auth` run.
The row's real job is to detect that the PVC stopped being captured.

### The line-protocol export

**Adding a bucket means adding it to that list**, or it is silently never exported — the same class of bug as the VPS backup gate's expected-set assertion ([monitoring.md](monitoring.md)), and the reason the list is explicit rather than a wildcard over `influx bucket list`.
A named bucket that does not exist is now a **named fatal error**: the pipeline `influx bucket list | awk` exits with awk's status, so a failed lookup used to leave the bucket ID empty and sail straight past `set -eu` into an opaque `export-lp` error.
Consequence for ordering: run `make health-influx-bucket-bootstrap BUCKET=cloudflare` **before** the apply that adds `cloudflare` here, or the next night's export fails.

**A new bucket is three edits, not two.**
Create it, add it to the `for B in ...` list in `influx-export-lp.sh`, **and** raise `LP_EXPECTED` in `homelab/health/scripts/influx-backup.sh`.
That last one is the denominator of the `buckets=n/m` the `health-influx-backup` heartbeat carries, and it is a literal because the bucket list lives in the other pod's script and cannot be read from the driver.
Nothing breaks if it drifts — the export already fails by name on a bucket it cannot find, so on the success path n always equals the real count — but a `buckets=7/6` in the heartbeat is the visible tell that somebody edited one and not the other.

**InfluxDB restore drill:** `influx restore --full` self-defeats — it clobbers its own auth mid-restore.
Use scoped `influx restore --bucket <name>` instead.
First drill passed 2026-07-26.
Quarterly drills must also exercise the still-untested disaster-recovery path: `--full` onto a brand-new, never-`setup` instance.

### Grafana Cloud over PDC, not a restore runbook

Grafana Cloud serves every dashboard from September 6, 2026, and Git Sync versions them in `github.com/mnbf9rca/grafana-dashboards`.
So there is no `grafana.db` to dump and no Grafana restore to run.
A lost dashboard comes back from that repository, not from this cluster.
See [Grafana Cloud over Private Datasource Connect](#grafana-cloud-over-private-datasource-connect).

## Upgrading the health stack

Keel follows the configured floating Deployment images.
Nightly backups are accepted for recovery; an extra dump is optional rather than a prerequisite for each update.

Run `make health-upgrade` from the `cynexia-homelab` context when an additional recovery dump is needed.

    make health-upgrade

The existing target creates a one-off Job from `cronjob/influx-backup`, waits for it, and tails the log.
It applies and merges nothing.
Its printed manual deployment guidance does not govern routine floating-image updates.

**It covers the namespace's one stateful component.**
InfluxDB is what a health-stack bump can migrate in place, so the native backup and the line-protocol export are the logical rollback for it.

**It verifies nothing of its own.**
`influx-backup.sh` already asserts its own artifacts — the shipped scripts are non-empty, every expected bucket exists, and every prune glob matches something — and it fails the Job if any of that does not hold.
A second, weaker copy of those assertions inside the Makefile would only create a place for the two to disagree, so the target's verdict *is* the Job's exit status.

**Those are existence checks, so they say nothing about age.**
A stale dump satisfies every one of them.
Artifact freshness is checked thirty minutes later by a different Job — this CronJob runs at 02:30 and the restic gate at 03:00, with its 30-hour window described in [monitoring.md](monitoring.md) — so a `health-upgrade` that passes proves the dump exists and is well-formed, not that anything upstream is still producing data.

**Where the numbers are — and they moved on August 26, 2026.**
They used to be in the healthchecks.io ping body only.
The heartbeat that replaced it is one line and carries only `verdict=` and `buckets=n/m`, so the exit trap now also prints a `detail:` line to the pod log carrying everything the body did: the native-dump size (`native_kib=`, `native_mib=`), the line-protocol size and file count (`lp_kib=`, `lp_files=`, one export per bucket) and the two prune counts.
`make health-upgrade` tails that log, so the numbers are in front of you rather than in a third party's Events page.

**On failure, the log ends with whatever failed.**
That is a `FATAL:` line when `influx-backup.sh` or one of the scripts it runs recognises the fault and names it, and the underlying tool's own error — kubectl's, influx's — when it does not.
Do not expect a particular shape: read the tail.
The heartbeat carries `failed_step=` whenever the script exited normally, which is every failure except a kill — an out-of-memory kill, a node eviction or the active deadline leaves no exit trap to run and so no push at all, which is what turns the monitor DOWN by silence instead.

**A manual dump pushes to `health-influx-backup`.**
The Job inherits the CronJob's pod spec, push URL included, so the monitor's heartbeat history shows the manual run alongside the nightly ones.
That is expected; do not read it as an out-of-schedule nightly backup.

**The wait is 600 seconds, and that number is measured.**
The two retained nightly runs took 26 and 25 seconds start to completion, and a timed run of the target itself took 27 — a manual `--from=cronjob/` Job behaves like a scheduled one.
So the wait is roughly twenty times the observed span — room for a cold image pull and for years of growth, and still far below the CronJob's own `activeDeadlineSeconds` of 3600, which is what kills a hung run.
If the wait expires, the target says so, leaves the Job in place to be inspected, and exits non-zero.
It never reports a dump it did not watch finish.

**It refuses to start if a dump is already running, whatever it is called.**
`concurrencyPolicy: Forbid` governs only the Jobs the CronJob itself creates, so the target does its own check — and it filters on the Job's `ownerReferences`, not on its name.
`kubectl create job --from=cronjob/influx-backup` sets that owner and a `cronjob.kubernetes.io/instantiate: manual` annotation, so a by-hand dump is as visible to the guard as a nightly one and you can name it anything.
The one thing it cannot see is a Job someone hand-rolls with a copied pod spec and no owner reference, which no procedure here produces.

Select a known-good image version for rollback.
Remove that workload's keel annotations during recovery.
A tag change cannot restore InfluxDB data or a lost Garmin token cache.
Use the InfluxDB restore procedure or Garmin re-authentication procedure as appropriate.

`influxdb-mcp` follows `stable`.
Revert its build input through a pull request to promote the previous image again.
A temporary pinned image needs its keel annotations removed.

## Cloudflare analytics ingest

`homelab/health/cloudflare-analytics.yaml`.
Hourly CronJob at `37 * * * *` that copies Cloudflare edge traffic data and page-load beacon data into the `cloudflare` bucket before Cloudflare deletes them.

Cloudflare keeps a bounded window of analytics: **31 days** of per-zone edge requests and **184 days** of account-level page-load beacons, as measured on 2026-10-21 (the job was written when the edge window was 8 days and a query could not span more than a day; both have since widened, so the script reads the live figures from the GraphQL settings node on every run instead of assuming them).
That window answers "what is happening right now" and is useless for "was this normal?", the question a webshell sweep raises.
This job is the retention fix; nothing about the Cloudflare configuration changes, and the token is read-only.

### Shape

| | |
|---|---|
| Zones | Every zone the API token can see, enumerated with `GET /zones` on every run (since 2026-10-20); a zone added to the account is ingested from its next run, seeded from Cloudflare's whole retention window. The account id comes from the same listing (`result[].account.id`) and the job expects exactly one |
| Datasets | `httpRequestsAdaptiveGroups` per zone and, since 2026-10-21, `rumPageloadEventsAdaptiveGroups` for the account under `viewer.accounts`; both grouped by `datetimeHour` |
| Bucket | `cloudflare`, **infinite** retention, raw hourly rows, no downsampling |
| Measurement `http_requests` | Tags `zone`, `host`, `path`, `status`, `country`, and since 2026-10-20 `method`, `bot_category` (Cloudflare's `verifiedBotCategory`, empty stored as `none`), `security_source` (`securitySource`) and `client` (`uptime-kuma` for a `Uptime-Kuma/` user agent, `other` for everything else; the raw user agent is never stored), and since 2026-10-21 `content_type` (`edgeResponseContentTypeName`, empty stored as `none`); fields `count`, `sample_interval`. Points older than the re-ingest floor described below lack the newer tags. A referrer tag was planned and is not possible on this plan: `clientRefererHost` is refused (`code: authz`) and is absent from the dataset's `availableFields`; referrers come from the beacon |
| Measurement `page_loads` | One point per hour per `host` (`requestHost`), `path` (`requestPath`, truncated exactly as the edge path is, `FULL_PATH_HOSTS` included), `referer_host` (`refererHost`, empty stored as `none`), `country` (`countryName`) and `device` (`deviceType`), plus the constant tag `source=beacon`; fields `count` (page loads), `visits` (`sum.visits`) and `sample_interval`. `refererPath` is never requested. Every host that is `family-foqos.app` or beneath it is dropped before the write, by operator ruling. Only hosts that carry the Cloudflare beacon script appear at all |
| Monitoring | The `homelab-cloudflare-analytics` uptime-kuma push monitor: `up` on exit 0, `down` otherwise |

Two bookkeeping measurements share the bucket: `ingest_status` (one point per stream per committed chunk, tagged `source=cloudflare,zone=<zone>` for an edge stream and `source=beacon` for the beacon; points from before 2026-10-20 carry no `zone` tag and were one marker for every zone) and `ingest_gap` (see below).

### Why the script is Python

Scheduled work in this repo defaults to POSIX `sh` in a mounted script file.
This job is Python, for three reasons, each a failure mode this repo has already hit:

- **Cloudflare answers a failed query with HTTP 200 and an `errors` array in the body.**
  Telling that apart from "no traffic" by grepping JSON in `sh` is precisely the shape that made `ingest-freshness` report STALE for 25 days.
- Rows must be **aggregated in memory** before writing.
  Path truncation merges several source paths into one series and row-cap subdivision splits one hour across several responses; both need keyed summation.
- Tag values are **user-controlled URL paths** and need real line-protocol escaping.

Standard library only, so there is no `pip install` at run time and the job depends on nothing but the two APIs it talks to.

### The resume rule

The watermark is the newest `ingest_status` commit marker **per stream**, read from the `cloudflare` bucket on every run.
Edge markers carry `source=cloudflare,zone=<zone>`; the beacon marker carries `source=beacon`.
The query filters to that measurement and its `count` field, then applies `last()` on the native series before selecting the output columns.
It reads no traffic or beacon data points, and the storage selector returns one row per marker series instead of merging the bucket's history in memory.
The range still starts in 1970 so an old marker remains visible for retention-gap reporting; shard-index metadata work can grow as the bucket gains shards.
There is no external cursor: markers live in the same bucket and backup as the data, and deletes and restores must treat both together.
A restored bucket resumes from its restored markers.
A stream with no marker, whether a new zone, an empty bucket or a data-only restore, seeds from Cloudflare's whole available retention window.
That may replay existing data, but it never uses a later traffic point to skip an unfinished chunk.
Missing markers cannot establish the completeness of history Cloudflare no longer holds.

**The retention floor is read, not assumed.**
Each run makes one GraphQL settings query (`viewer.zones.settings.httpRequestsAdaptiveGroups.notOlderThan` for the first zone, applied to all because every zone is on the same plan, and `viewer.accounts.settings.rumPageloadEventsAdaptiveGroups.notOlderThan` for the beacon), subtracts it from the run's start, rounds **down** to the hour and adds a two-hour margin.
The floor is therefore constant across a clock hour and starts between one and two hours inside Cloudflare's window (the rounding gives back up to 59 minutes of the margin), so a run that takes most of an hour never straddles it whatever minute it starts at; a query that does straddle it is refused loudly (`code: quota`, "cannot request data older than"), not truncated, which fails that stream for the run, and a stream with no watermark then skips that hour silently next run.
Measured on 2026-10-21 at 18:18:48 UTC: `notOlderThan` 2,678,400 s (31 days) for the edge and 15,897,600 s (184 days) for the beacon; the hour 2026-09-20T19:00Z returned 64 rows for `cynexia.com` and 18:00Z was refused.
The zone-less `ingest_status` marker written before 2026-10-20 was used as a floor on the first enumerated run, to stop the two already-covered zones re-fetching their history, and it lifted the 19 new zones past the hours their first run had not reached: 14:46 to 19:00 UTC on 2026-10-20 were never fetched for them, and hour 14 is partial.
The floor is gone; those hours are recoverable only by deleting the new zones' points from 14:46:14 UTC onward so the next run rewinds to 12:00 and refetches them, which is the operator's call.

Every run then rewinds **2 hours** behind that watermark and **floors the result to the hour**, because the final hour of the previous run was almost certainly still in progress when it was written.
Re-ingestion is free: same measurement, same tag set and same timestamp overwrite in InfluxDB.

The floor is load-bearing (fixed 2026-10-20).
Cloudflare applies `datetime_geq` to the raw request time and only then groups by `datetimeHour`, so a window starting at 18:37 returns hour 18 as its 18:37–19:00 slice, and the write overwrites that hour's full count with the slice: measured at 1,982 requests from :00 against 568 from :37.
The watermark is the previous run's wall-clock minute, so before the fix every hour two behind a run was cut down to its last 23 minutes; those hours are permanently short, and nothing is backfilled.

That same overwrite is why **adding a tag double-counts roughly the two hours around the change**, and that is an accepted residual.
The first run with a new tag cannot overwrite the overlap window's old-tag-set points, so it writes a second series beside them, and nothing in the script can avoid that without deleting points.
Observed on 2026-10-20, when the schema changed twice (the `method` tag, then `bot_category`, `security_source` and `client` together), for `cynexia.com`: hour 19 UTC is stored three times (2,076 requests in each of the three tag sets), hour 20 carries its old 20:00–20:37 slice (1,264) and a method-only copy (2,367) beside the full hour (2,367), and hour 21 carries a method-only partial (1,121) beside the full hour; about 8,900 extra requests across those three hours and none after.
A panel that sums `count` by hour reads those hours high; a panel filtered on `exists r.client` is exact from 19:00 UTC that day.
The `content_type` tag of 2026-10-21 was added the other way, with a delete-and-refetch of the whole window ([below](#re-ingesting-with-a-new-tag-set)), so it has no double-counted hours; points older than that refetch's floor keep the nine-tag set.

Backfill runs in **23-hour chunks**, at most **8 chunks per zone per run**; the beacon stream is bounded by the call budget alone.
Chunks stay under a day even though the settings node now allows 30-day edge and 93-day beacon spans, because **adaptive sampling coarsens with the span**: the same beacon week fetched as one span came back at `sampleInterval` 10 (44 rows), and as seven one-day windows at `sampleInterval` 1 (353 rows, 398 loads).
Each stream's chunks are committed oldest-first; a failed chunk ends that stream for the run and the other streams carry on, so a zone that fails every run cannot starve the zones sorted after it.
Because the watermark is per stream, the failed stream resumes from its last committed chunk next run and no watermark can move past hours it never fetched; the run still exits non-zero with `verdict=failed`, naming the first failure.
The first run after a stream appears is the expensive one: up to 8 chunks for a zone, or as many as the budget allows for the beacon, one call each plus any row-cap subdivision, inside the 180-call budget shared by every stream in the run.
A stream does not start a chunk with fewer than 8 calls left; it stops cleanly and counts as `catching_up=` in the heartbeat, so a catch-up longer than one run — 21 zones after an outage, the 31-day re-ingest, the beacon's 192-chunk seed — converges over successive hourly runs with the heartbeat green.
A chunk that fans out past the budget once started still fails loudly: a stream that cannot finish one chunk inside the reserve is stuck, and stuck must not read as catching up.

A successfully-queried chunk with **zero rows** still writes its `ingest_status` point.
Without that, a genuinely quiet month would look identical to a month of broken ingestion and would trip the gap alarm below for no reason.

**A chunk's marker is written last.**
A chunk over 5,000 series is sent to InfluxDB in several batches, so a later batch can fail with earlier ones already durably stored.
The `ingest_status` marker is appended after every data point and is the sole progress signal.
Until that final marker is written, the next run resumes from the preceding committed chunk with its usual two-hour overlap and replays the unfinished chunk.
The first chunk of a stream with no marker is replayed from the retention floor.
Data points remain ordered oldest-first so a partial write is a chronological prefix, but they no longer advance the watermark.

### Gaps are permanent, so they are loud

If an hour **after the watermark's hour** is older than Cloudflare's retention floor, it is gone and no future run can recover it.
Hours at or before the watermark that have fallen behind the floor are not a gap: they are stored, and the fetch simply starts at the floor instead of rewinding (changed 2026-10-21; before that any rewind below the floor was reported as a gap, which raised a false alarm whenever the two-hour overlap alone crossed it, and would have turned every delete-and-refetch into 21 gap markers).
The job then:

1. logs the exact missing range,
2. writes an `ingest_gap` point (fields `missing_hours`, `gap_end`) timestamped at the gap start, so the hole is visible on a dashboard instead of reading as a quiet week, and
3. **exits non-zero**, so `homelab-cloudflare-analytics` is pushed DOWN with `verdict=gap`.

It still ingests everything that *is* still available in the same run.
The alarm fires once: the next run's watermark is current again, which is the intended behaviour — a permanent hole should be recorded permanently, not re-alerted hourly.

`ingest_gap` deliberately uses a field named `missing_hours`, not `count`.
The watermark query filters on `_measurement == "ingest_status"` and `_field == "count"`, so a gap marker can never advance progress and claim the hole was filled.

To surface gaps, add an **annotation** query on `ingest_gap` to the Cloudflare dashboard.
A panel over `http_requests` alone will not show them.

### Cardinality

Path is by far the highest-cardinality dimension — karakeep alone emits a distinct path per asset UUID — so paths are truncated to their first two segments, with `/*` appended when segments were dropped (`/api/v1` and `/api/v1/*` stay distinguishable).
Hosts listed in the CronJob's `FULL_PATH_HOSTS` env var keep their full path.
It is empty by default; every host added there trades series cardinality for path detail.

The series key gained `method`, `bot_category`, `security_source` and `client` on 2026-10-20 and `content_type` on 2026-10-21, so a series is now one combination of all ten tags per hour.
`content_type` is low-cardinality (15 values on `cynexia.com` over a day, 3 on `robertaleck.com`) and changed no zone's row count: the two zones at the 10,000-row cap were already there, and the rest are far under it.
Of those, `client` is the deliberate collapse of Cloudflare's `userAgent` dimension into two values, because the raw user agent is unbounded, attacker-chosen text; the dimension is still requested so Cloudflare splits the groups by it, which inflates the rows a query returns before aggregation collapses them again.
That inflation is what the row-cap subdivision below absorbs.

Privacy is a second, per-zone collapse on top of that, in `PRIVATE_PATH_PREFIXES` in the script: for `family-foqos.app`, any path under `/profile/` or `/navigate/` is stored as `/profile/*` or `/navigate/*`, because the next segment names a person.
It is keyed by the zone's name as Cloudflare lists it, not by hostname, and the counts under a prefix sum into the one masked series.

### Sampling

`sample_interval` is stored per point and **never applied**, on both measurements.
Measured on 2026-10-21, Cloudflare's `count` is **already extrapolated**: a beacon week fetched as one span returned 44 rows at `sampleInterval` 10 with `count` 440, and every single-sample row in either dataset carries `count` equal to its interval (edge rows of `(40, 40)`, `(6, 6)`; beacon rows of `(10, 10)`), which is what Cloudflare's own sampling page describes as "an estimate derived from the sampled value".
Multiplying by the interval would therefore apply the sampling twice; a panel sums `count` as it is.
The stored interval is the estimate's precision, and it is why chunks stay narrow: edge values in 23-hour windows are 1.03–1.14, effectively unsampled, and beacon values in 23-hour windows are 1 for recent weeks and up to 20 for days several weeks old, which are stored more coarsely whatever the span.

### Row-cap subdivision

Both datasets cap a response at 10,000 rows and offer no cursor.
A chunk returning exactly the cap is assumed truncated, halved, and re-queried — recursively, down to a 1-minute floor.
Aggregation makes the halves recombine into the same per-hour totals.
`cynexia.com` and `robertaleck.com` hit the cap in every 23-hour window (the `userAgent` dimension splits their groups finely before `client` collapses them again) and subdivide once or twice; no other zone comes near it, and the beacon returns a few hundred rows a week.
A run is capped at 180 GraphQL calls; exhausting that budget mid-chunk is a loud failure, not a silent truncation, so each affected stream's watermark stays put at its last committed chunk and the next run resumes it there.
Cloudflare's user limit is 300 queries per 5 minutes and burning it would break the next several hourly runs too.

### Re-ingesting with a new tag set

A new tag cannot be added in place without a double-counted window (see the resume rule above), so the way to add one is to delete every point the job can refetch and let it refetch them, with the CronJob suspended between the apply and the delete so no run writes the new tag set beside the old one.
Rows older than the floor keep the old tag set for good: nothing can refetch them.

The delete's `--start` must equal the floor the refetching run will compute, which is the hour Cloudflare's `notOlderThan` lands in plus the two-hour margin, and that floor is constant across a clock hour.
So the delete and the manual run must happen in the **same UTC clock hour**: earlier and the surviving old-tag hour just below the floor is refetched beside itself (one double-counted hour), later and the hour at the old floor is deleted and never refetched (one lost hour, reported as `verdict=gap` once).
`influx delete` accepts only `=` and `AND` in a predicate, so the three measurements take three commands.
The sequence, done on 2026-10-21 for `content_type`:

1. Suspend: `kubectl -n health patch cronjob cloudflare-analytics -p '{"spec":{"suspend":true}}'`, then `make apply-homelab` from the branch, then the same patch again at once, because the manifest declares `suspend: false` and the apply reset it (that declaration is what lets step 4 end the suspension with an apply instead of a patch).
2. Measure the floor: run the settings query, confirm with a one-hour edge query at the resulting hour and one just before it (the first must return rows and the second must be refused), and take the refused hour plus two, which is the first accepted hour plus one and what the `START` expression below computes.
3. Delete, as the operator, inside the pod (`$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN` expands inside the pod's single-quoted shell; the `--start` is computed on the Mac in the same clock hour as the run that follows):

   ```bash
   START="$(date -u -v-31d -v+2H '+%Y-%m-%dT%H:00:00Z')"
   for m in http_requests ingest_status ingest_gap; do
     kubectl -n health exec deploy/influxdb -- sh -c '
       influx delete -o cynexia --bucket cloudflare \
         --start "$1" --stop 2262-04-11T23:47:16Z \
         --predicate "_measurement=\"$2\"" \
         -t "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN"' sh "$START" "$m"
   done
   ```

   The `ingest_gap` delete is harmless and keeps the bucket honest: a gap marker inside the refetched window would describe a hole the refetch fills.
4. Run one manual job: `kubectl -n health create job --from=cronjob/cloudflare-analytics cf-analytics-<reason>`.
   Expect `verdict=gap` when a zone's newest surviving `ingest_status` marker predates the hour below the floor.
   Let the `backoffLimit: 1` retry run and report `verdict=ok`.
5. Delete each false `ingest_gap` marker the first pod wrote: every marker whose `_time` is between the floor minus 23 hours and the floor.
   Read them first, then delete one zone at a time:

   ```bash
   kubectl -n health exec deploy/influxdb -- sh -c '
     influx delete -o cynexia --bucket cloudflare \
       --start "$1" --stop "$2" \
       --predicate "_measurement=\"ingest_gap\" AND zone=\"$3\"" \
       -t "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN"' sh "<floor minus 23h>" "<floor>" "<zone>"
   ```

6. Unsuspend with `make apply-homelab` from the branch and confirm `make diff-homelab` is empty.
   The refetch converges over several hourly runs under the call budget; each one reports `catching_up=` until it is done.

The false gap in step 4 is a standing artefact of this runbook, not of normal operation, and it will recur on every re-ingest.
In normal operation every hourly run writes a zone-tagged `ingest_status` marker at `now - 1s` for every zone, traffic or not, so a zone's watermark is at most about an hour old and `resume()` can only report a gap after a 31-day outage, which is a real gap.
The delete removes the data and commit markers from the floor `F` onward, so a zone's watermark becomes its newest surviving commit marker below `F`.
A zone then fires when that marker's hour is earlier than `F - 1h`.
This can happen when the floor lands inside a 23-hour catch-up chunk: the chunk's end marker was deleted and its preceding marker is much older, even though data below `F` survived.
Traffic points no longer rescue busy zones from this conservative warning; every zone in that marker state can fire, whether it had requests in the hour below `F` or not.
The 2026-10-22 observation that only `making-tracks.app` fired belonged to the old data-point lookup and does not predict which zones fire now.
Zones with no surviving marker seed from `F` without a gap, and the false-gap cleanup in step 5 still applies.

No tolerance for short gaps is added, because it would mask the real one-to-two-hour gap a 31-day outage produces.
The first run of a long catch-up also stops at the call budget: the 2026-10-22 run committed 8 chunks per zone, 172 chunks and 173 of 180 calls, and the beacon reached only six chunks.

### First-run setup

The job cannot run until three things exist.
None of them are created by `make apply-homelab`.

1. **Cloudflare API token**, read-only and account-wide (operator ruling, 2026-10-21): **`Zone: Read`** to list the zones, **`Zone Analytics: Read`** for the edge dataset, **`Account Analytics: Read`** for the page-load beacons and **`Account Settings: Read`** for the settings node that reports retention.
   The job lists the zones with `GET /zones` on every run and reads analytics for each; it never writes to Cloudflare, so any edit scope is blast radius bought for nothing.
   Store as `op://Homelab/cloudflare/api-token`.
   The `zone-ids` field on that item is read by nothing since 2026-10-20.
2. **uptime-kuma push monitor** `homelab-cloudflare-analytics`, 3600s interval with one retry at 7200s.
   Token into `op://Homelab/health-healthchecks/cloudflare-kuma-push-token`.
3. **InfluxDB bucket and token**: `make health-influx-bucket-bootstrap BUCKET=cloudflare`, in a plain terminal.
   See below.

Then `make apply-homelab`, and force the first run rather than waiting an hour:

```bash
kubectl -n health create job --from=cronjob/cloudflare-analytics cf-analytics-manual
kubectl -n health logs job/cf-analytics-manual
```

The first run seeds every stream from its retention floor and reports no gap, because nothing was ever lost; it stops at the call budget and the following hourly runs finish the seed with `catching_up=` in the heartbeat.
Read the log: it names the retention it read, every chunk, the row count per stream, and the GraphQL budget consumed.

**Smoke-test the query shape on that first run.**
The `avg { sampleInterval }` and `sum { visits }` selections are taken from the GraphQL schema, not from a doc page that spells them out; if Cloudflare names one differently the run fails loudly with the `errors` array in the log, and the fix is one line in `homelab/health/scripts/cloudflare-analytics-ingest.py`.
It cannot fail silently.

## Withings ingest

`homelab/health/withings-ingest.yaml`.
CronJob at `7,22,37,52 * * * *` — every 15 minutes — that pulls one Withings account's measure groups into the `withings` bucket.

The scale produces body-composition detail that Apple Health never receives.
Weight arrives here and in `apple_metrics`, deliberately, and the two are not deduplicated: the buckets stay separate and a dashboard panel picks the one it wants.

### Shape

| | |
|---|---|
| Endpoint | `POST https://wbsapi.withings.net/measure`, `action=getmeas`, `category=1` |
| Bucket | `withings`, **infinite** retention |
| Measurement | `withings_measure_group`, one point per measure group; tags `person`, `grpid`, `deviceid` and `model`; one float field per measure, named by the rule below. No string field |
| Image | `python:latest`, matching `cloudflare-analytics`, with `imagePullPolicy: Always`; no keel annotations on the CronJob |
| Deadlines | `startingDeadlineSeconds: 600`, `activeDeadlineSeconds: 600`, `ttlSecondsAfterFinished: 259200` |
| Monitoring | The `Withings-ingest` uptime-kuma push monitor: `up` on exit 0, `down` otherwise |

Every 15 minutes rather than six-hourly, so a weigh-in reaches a dashboard within a quarter of an hour instead of within six.
The cadence is safe on both budgets a faster schedule could blow.
A steady-state run makes four HTTP requests, two of which reach Withings — the token refresh and one `getmeas` — against an account limit of 120 requests a minute.
And the refresh token rotates on every refresh whatever the interval, so 96 rotations a day exercise the persist-before-use rule rather than threaten it: that rule is what makes rotation routine.
A missed window is still picked up whole by the next run, because the resume point is `max(_time)` over the bucket.

Both deadlines sit at 600 seconds, below the 900-second interval.
`activeDeadlineSeconds` must stay below it: under `concurrencyPolicy: Forbid`, a deadline equal to the interval lets one hung run block the next tick.
`successfulJobsHistoryLimit: 3` and `failedJobsHistoryLimit: 2` bound the retained Jobs at 96 runs a day; `ttlSecondsAfterFinished` no longer does.

### Why the script is Python

The same three reasons as `cloudflare-analytics`, each a failure this repo has already hit.

- Withings answers a failed call with HTTP 200 and a non-zero `status` field in the body. Grepping a JSON body in `sh` for that is the shape that made `ingest-freshness` report stale for 25 days.
- The refresh token must be written atomically before the new access token is used.
- Measure values arrive as `(value, unit)` pairs needing `10 ** unit` scaling, computed with `decimal.Decimal` so `74850` at unit `-3` renders `74.850` and never `74.85000000000001`.

Two libraries were rejected.
`aiowithings` does not implement the refresh grant at all — its client takes a callback that must return a valid access token, so you write the refresh POST either way — and it would add an async runtime, `aiohttp` and `yarl` to an image with no pip.
`withings-sync` flattens its JSON export and drops measure types it does not know, exits 0 on an API error, and overwrites its token file with nulls on a Withings 5xx.
That last failure is the one this design spends most of its care avoiding.

### The token rule

Withings rotates the refresh token on **every** refresh.
The old one survives for eight hours after the new one is issued, **or** until the new access token is first used, whichever comes first.
That is Withings' own figure, not an estimate: the developer guide page [Access and refresh tokens](https://developer.withings.com/developer-guide/v3/integration-guide/public-health-data-api/get-access/access-and-refresh-tokens-no-recover/) states both halves of the rule, and support article 360018514178, "API - Improving the refresh token expiration", is where that grace was introduced.

Three rules follow, and they are the whole of the protection:

1. **Persist the rotated token before using the new access token.** A crash in that window is then a retry. Persist last and one becomes a permanent unlink that only a browser repairs.
2. **Write atomically.** `write_state` is the only code that touches the file. It writes a temporary file in the same directory, `fsync`s it, `os.replace`s it, then `fsync`s the directory. On any exception it unlinks the temporary file and re-raises, so the previous contents stay intact and valid.
3. **Never write on a bad response.** A non-zero Withings `status`, a non-2xx, a body that is not JSON, or a body missing `access_token` or `refresh_token` all raise before `write_state` is reached.

The access token is never persisted: it lives three hours and is refreshed on every run.
No token is ever logged — every error path reports a class name and a stage, never a response body.
The one value the log does name is the **name** of an unset environment variable, printed by the exit handler when `env()` raises, because a pod log reading "exiting 1" against a heartbeat saying `failure=refresh` sends you to a browser re-authorization that fixes nothing.

**A `failure=token_persist` heartbeat is the one thing to act on quickly.**
It means the refresh succeeded, the new token was lost, and the old one is running down an eight-hour clock.
Fix the volume and force a run inside that window and nothing is lost; miss it and the fix is a browser re-authorization.
Every other failure is safe to leave until the next scheduled run.

### The resume point

The data is its own watermark.
Each run reads `max(_time)` over the `withings` bucket, so the token file holds a credential and nothing else.

```flux
from(bucket:"withings")
  |> range(start: 1970-01-01T00:00:00Z)
  |> filter(fn: (r) => r._measurement == "withings_measure_group")
  |> group()
  |> max(column: "_time")
  |> keep(columns: ["_time"])
```

**The measurement filter is load-bearing and the field filter is gone.**
The old query filtered `_field == "value"` because the bucket then held a float field and a string field, and a bare `group()` over both answered `schema collision: cannot group float and string types together` — an error body that parses as "no data" to a naive reader, which is how `ingest-freshness` reported STALE for 25 straight days.
The wide schema has no string field, so nothing needs filtering out, and a `_field == "value"` filter would now match nothing at all and read as an empty bucket on every run.
The measurement filter replaces it for a different reason: it scopes the watermark to this measurement, which is what made the first run after the rename find an empty result and page the whole account into the new shape.

**A failed query is not an empty one.**
An empty result means the bucket has never been written and the run seeds from `FIRST_RUN_START` (2009-01-01).
A non-2xx, a 2xx carrying an InfluxDB error object, or an unparseable `_time` fails the run — treating a broken query as an empty bucket would re-backfill the whole account every six hours.

The query runs **before** the refresh, so an InfluxDB outage costs no token rotation.

The window is `lastupdate = min(max(_time), now) - 7200`.
`lastupdate` filters on Withings' modification time, not measurement date, so a weight recorded three days ago and synced this morning is returned and lands at its own date.
The clamp to now is one line and closes the only path that skips data: a scale with a wrong clock can date a point in the future, which would otherwise push `lastupdate` past the present.
Overlapping windows are harmless, because an InfluxDB write of an identical measurement, tag set, field key and timestamp overwrites rather than adds — so re-running the job is always safe.

### Schema

**One measurement, `withings_measure_group`, one point per measure group** — one weigh-in, one typed height, or one cuff reading.
The name is new so the old and new shapes can never share a measurement.

Three faults in the shape it replaced, in the order they mattered.
A pivot on `type_name` returned one of five segmental positions as the whole-body value, silently, and an LLM writing one Flux string per question wrote exactly that query.
`grpid` was a string field, so there was no per-reading entity to filter or group on and both dashboards fabricated row keys.
And the string field poisoned every aggregate: an ungrouped `max(column: "_time")` failed with `schema collision`, which reads as "no data" to a naive caller.

Four tags, **all group-level**, so editing `TYPES` moves a field key and never a point's identity:

- `person` — the `PERSON` constant.
- `grpid` — the group's own id, the per-reading entity. A group without one raises rather than being written: as a tag, an absent value is a point that cannot be told apart from the next one.
- `deviceid` — the device, or the literal `unknown` for a manual entry.
- `model` — the model name exactly as the API sent it, and absent where the group sends none. Groups from before 2022 carry none, and no backfill step invents one.

**One weigh-in can span several groups**, so `grpid` is the group's identity and not the reading's: on 2026-09-04 the BodyFit split one weigh-in into three groups at the same timestamp, one holding the body composition, one `heart_pulse` alone and one `pulse_wave_velocity` with `vascular_age`.
A query that wants one row per weigh-in therefore keys on `_time` and `deviceid`, and keying on `grpid` yields one row per group with the extras empty in every column the first one filled.
Measured across all history: one such moment on the BodyFit, none on the Body+.

`modelid` is **not** written: it is the same fact under a second name, on a point `deviceid` already keys.
**Row keys in queries and dashboards use `deviceid`, never `model`**, because a `grpid` written once with `model` and once without would leave two series and split the device whose older groups carry none.
The guide's dedupe query detects exactly that, and a wipe-and-backfill fixes it.

**The naming rule.** One float field per measure, holding `scaled(value, unit)`:

```
name(code)      = TYPES[code][0]                                if the code is known, else "type_<code>"
suffix(pos)     = POSITIONS[pos]                                if the position is known
                  "position_<pos>"                              if it is not
                  "position_none"                               if the measure carries no position
segmental(code) = name(code) ends in "_segments"
repeated(code)  = this group holds more than one measure with this code
field           = name(code)                                    if neither
                = name(code) minus "_segments" + "_" + suffix(pos)  if either
```

**Repetition is read from the group, never from a hard-coded set of codes**, so a new segmental code needs no edit: five measures of an unknown code 176 become `type_176_right_arm` and its four neighbours.
`position` is consulted only for a repeated or per-position code, which discards the electrode path that whole-body types carry — types 168 and 169 arrive at position 7, `whole_body`, and are still written under their bare names.
A `TYPES` name ending `_segments` is per-position by construction and takes a suffix even when it arrives alone, because a partial reading would otherwise write a bare `fat_free_mass_segments`: a key in neither vocabulary, with its position discarded and no duplicate to stop the run.
The `_segments` strip happens in `field_name`; `TYPES` and `POSITIONS` are not edited to support it.

**The residue conventions.** An unknown code is written as `type_<code>`; an unknown position produces the suffix `_position_<n>`, so two unknown positions cannot collide; and a repeated code whose measures carry no position at all takes `_position_none`.
No name in `TYPES` matches `^type_[0-9]+$`, so residue and named fields cannot collide.
Naming a code later moves its field key, so historical points keep `type_<n>` and the column splits visibly — the wipe that a rename used to force is now optional.
Each run logs the count of unknown codes to the pod log, a count only, never to the heartbeat, whose value allowlist admits neither the count nor the codes.

**The duplicate stop, and its deliberate wedge.**
A duplicate field key inside one group raises `IngestFailed`.
Two cases reach it and only two: the same type code at the same position twice in one group, and a repeated code where more than one measure carries no position.
A new segmental code cannot reach it, because repetition is read from the group's shape.
The failure is loud and it wedges on purpose: `points()` raises, so no line is written for **any** group in that run; `STAGE` is still `fetch`, so the heartbeat reads `verdict=failed failure=fetch`, which is correct, because a group that cannot be shaped is a fault in what the fetch returned; the job exits 1 and the `Withings-ingest` push monitor goes `down`; and nothing having been written, the resume point does not advance, so every later run fails the same way, every 15 minutes, until a person looks.
There is nothing to clean up afterwards — the write never happened — and the repair is a `TYPES` or `POSITIONS` edit, or a naming-rule fix, followed by a normal run.
Accept it as a new way the job fails: it is two lines of code, and the alternative is a silently overwritten reading.

**Where the tables live.** `TYPES` and `POSITIONS` in `homelab/health/scripts/withings-ingest.py` are the source of record, and there is **no** copy of them in this document by design — the units-correction day of September 3, 2026 corrected five in one commit, and a table here is the copy that day would have left stale.
There is one other copy, `homelab/health/scripts/health-data-guide.md`, and it cannot be deleted: its readers are LLMs holding an MCP connection, with no checkout of this repository and no file system to read `TYPES` from.
A test method in `homelab/health/scripts/test_withings_ingest.py` parses that guide's units table and asserts every field name, unit and position in it against `TYPES` and `POSITIONS`, and `make check-script-lint` runs it as a `diff-*` and `apply-*` preflight.

**Provenance, in three tiers**, carried as comments on the `TYPES` lines: `spec` for all 43 codes, whose source is the documentation bundle Withings actually serves (`https://developer.withings.com/assets/js/main.8ae1c0ad.js` — `openapi.yaml` is no longer served as a file); `app-observed` for the five units the operator read off the Withings app because the spec states none; and `third-party` for `POSITIONS[7] = whole_body`, from the `aiowithings` enum and corroborated by the data.
Checked September 4, 2026: 43 codes each side, exact parity.
A spec **name** can change under a stable **code** — 196 was "Electrodermal activity feet" and is "Nerve Response Score (NRS)" today — and under the wide schema the numeric code leaves the data entirely, so `TYPES` is the estate's only code-to-name record.
`https://developer.withings.com/llms.md` is **not** a spec: it puts vascular age at code 140 where the spec says 155.
The four speculative nerve and electrodermal codes (158, 159, 197, 198) are deliberately not added — the account's two scales cannot emit them, and an unknown code is written as `type_<n>` and loses nothing.

**Cardinality, and the condition that would withdraw this shape.**
Series equal weigh-ins: about 460 today, about 730 a year at two readings a day.
That is roughly 70 times below the `cloudflare` bucket's series count.
**High-rate data — a sleep mat, continuous blood pressure — goes in its own measurement without a `grpid` tag.**
That withdrawal condition stands.

**Idempotent re-ingest.** Identity is `person,grpid,deviceid,model` plus `_time`, so an identical rerun overwrites the same point and `OVERLAP_SECONDS = 7200` is unchanged.
Editing `TYPES` moves a field key, not an identity.

**The old `withings_measure` measurement was deleted** once the backfill verified, in a `POST /api/v2/delete` over the bucket with its own read-write token.
There was no dual-live window: the data is 460 points, the ingest is idempotent, and the real rollback is `git revert`, wipe, re-run.

### Dashboard

Two hand-built dashboards, both deleted and rebuilt for the wide schema on the day it shipped.
Neither is provisioned from this repository, by design: both live in Grafana Cloud, which Git Sync versions in `github.com/mnbf9rca/grafana-dashboards`.
No dashboard JSON is committed here.

`withings` (uid `withings`) holds weight over time per scale, latest-reading stat tiles for weight, fat ratio, fat mass, muscle mass, hydration, bone mass, heart rate and blood pressure — each over `range(start: 0)`, so a tile is never blank merely because the cuff has not been used inside the dashboard window — a collapsed **Other** row holding height, and an unknown-codes panel.
That last panel is now `filter(fn: (r) => r._field =~ /^type_[0-9]+$/)`, which deleted the 43-entry `TYPES` literal the old one carried, and empty is its expected state.
Height reads `range(start: 0)` for the stat tiles' reason: it is typed by hand a handful of times in a lifetime, so on the default ninety-day window the panel is blank on every load.

`withings-body` (uid `withings-body`) holds the composition stack with display names as panel overrides, `Mass by limb`, left–right symmetry tiles over a real time axis, a `Weigh-ins` table of every group in the dashboard window with sparse columns, newest first, and the extracellular share of total body water.
The symmetry tiles no longer substitute `now()` for a time axis, because one weigh-in is now one row.

`Mass by limb` is one Bar chart panel, horizontal and stacked, replacing the three separate bar gauges it started as.
Its query takes the latest segmental fat mass and muscle mass and pivots them into one row per limb with columns `limb`, `fat_mass` and `muscle_mass`, in anatomical order, so each bar is one limb and the two components stack along it.
Per-segment value labels are off; the tooltip still carries every number.

**Two series, both measured, nothing derived — and the reason is a real property of the data.**
The panel briefly carried a third series, fat-free mass minus muscle mass, on the theory that muscle is part of lean mass.
At whole-body level that identity holds exactly and is Withings' own: `fat_free_mass` 67.09 less `muscle_mass` 63.75 is 3.34, which is `bone_mass` to the last digit.
**Per limb it does not.**
Both families sum correctly to their whole-body totals, but Withings distributes them differently across the segments — more muscle to the limbs, more fat-free mass to the torso — so segmental muscle mass is *larger* than segmental fat-free mass on both arms and both legs.
The remainder came out at −220 g per arm and −640 g and −620 g for the legs, positive only on the torso.
**The two families are not on one basis per segment, so they must not be subtracted there**, and `fat_free_mass_*` is not read by this panel at all.

The `Weigh-ins` table pivots on `_time`, `deviceid` and `model`, never on `grpid`, because one weigh-in can arrive as several groups — see [Schema](#schema).
Keying on `grpid` put three rows in the table for the 2026-09-04 BodyFit reading, two of them empty in every displayed column.

**No dedupe panel and no readings-per-scale panel.**
Neither query carries an alert, and a panel with no alert is not a detector.
Both stay in `homelab/health/scripts/health-data-guide.md`, which is where the question actually gets asked.

### First-run setup

The job cannot run until four things exist.
None of them are created by `make apply-homelab`.

1. **DNS for the callback host.** `withings.cynexia.net`, an A record to `10.100.0.100`. It exists only so the browser lands on something during authorization; Traefik answers 404 with the wildcard certificate and the code is read from the address bar.
2. **Withings client credentials** in 1Password as `op://Homelab/health-withings/` with `client-id` `[text]`, `client-secret` concealed, and `redirect-url` `[text]` holding `https://withings.cynexia.net/oauth-callback`. The application is registered as a Public API integration in the Development environment with that redirect URI.
3. **uptime-kuma push monitor** `Withings-ingest`, Push type, 1800s interval with one retry at 900s. Token into `op://Homelab/health-healthchecks/withings-kuma-push-token`, typed `[text]`.
4. **InfluxDB bucket and token**: `make health-influx-bucket-bootstrap BUCKET=withings`, in a plain terminal. It prints one live token, so run it outside an agent session.

The tree already carries the `withings-token` key on the `health-influxdb` Secret, its `.env.tpl` line and both Makefile variable list entries.
What has to exist is the vault field the `.env.tpl` line points at, and `op run` refuses every build, diff and apply target until it does.

Then apply, authorize, and force the first run — the section below is the same procedure.

### Re-authorization

The refresh token lives a year and every run renews it, so this is needed only after a full year with no successful run, or after the token file is lost.
The symptom is a `verdict=failed failure=refresh` heartbeat that repeats on every run.

There is no `make` target for this: it needs a browser, a 30-second code window and a paste, so it is a sequence you run by hand.

1. **Suspend the CronJob**, so a scheduled run cannot land in the middle of the exchange.
   At a 15-minute cadence this is not a formality: a tick fires at :07, :22, :37 or :52, so an unsuspended re-authorization is odds-on to collide with one.

   ```bash
   kubectl -n health patch cronjob withings-ingest -p '{"spec":{"suspend":true}}'
   ```

   This is not the `garmin-grafana` case.
   `replicas` is a committed field, so an apply resurrects an uncommitted scale-down; `suspend` is absent from the committed manifest and from its last-applied annotation, so a client-side apply leaves the patched value alone and the CronJob stays suspended across applies.
   Unsuspending is an explicit act.

2. **Read the live ConfigMap name.** It carries a content hash, so it changes whenever the script does.

   ```bash
   kubectl -n health get cm -o name | grep withings-ingest-script
   ```

3. **Authorize.** Substitute that name for `withings-ingest-script-XXXXXXXXXX` below, then run the script interactively in a one-off pod.

   ```bash
   kubectl -n health run withings-auth --rm -it --restart=Never \
     --image=python:latest --image-pull-policy=Always \
     --overrides='{
       "spec": {
         "securityContext": {
           "runAsNonRoot": true, "runAsUser": 65534, "runAsGroup": 65534,
           "fsGroup": 65534, "seccompProfile": {"type": "RuntimeDefault"}
         },
         "containers": [{
           "name": "withings-auth",
           "image": "python:latest",
           "imagePullPolicy": "Always",
           "command": ["python3", "/app/ingest.py", "--auth"],
           "stdin": true, "stdinOnce": true, "tty": true,
           "env": [
             {"name": "PYTHONUNBUFFERED", "value": "1"},
             {"name": "PYTHONDONTWRITEBYTECODE", "value": "1"},
             {"name": "WITHINGS_CLIENT_ID",
              "valueFrom": {"secretKeyRef": {"name": "health-withings", "key": "client-id"}}},
             {"name": "WITHINGS_CLIENT_SECRET",
              "valueFrom": {"secretKeyRef": {"name": "health-withings", "key": "client-secret"}}}
           ],
           "volumeMounts": [
             {"name": "script", "mountPath": "/app", "readOnly": true},
             {"name": "state", "mountPath": "/state"}
           ]
         }],
         "volumes": [
           {"name": "script", "configMap": {"name": "withings-ingest-script-XXXXXXXXXX"}},
           {"name": "state", "persistentVolumeClaim": {"claimName": "withings-tokens"}}
         ]
       }
     }'
   ```

   The command above carries no trailing arguments, because the override already sets `command`: pass them as well and `kubectl` appends them to that command as `args`, which works only because the script tests for `--auth` anywhere in `sys.argv`.
   The `--auth` run pushes no heartbeat, because it is an operator action rather than a scheduled run.

   The pod prints the authorize URL and waits.
   Open it, sign in, approve, and paste the whole redirect URL from the address bar back at the prompt.
   **The code lives 30 seconds**, so have the terminal at the prompt before you open the URL.
   On success the pod prints `wrote /state/withings_tokens.json (refresh token, userid)` — the shape, never the value — and exits.
   A `ConfigMap not found` failure means the hash went stale: re-read the name and re-run.

4. **Unsuspend and force a run.**

   ```bash
   kubectl -n health patch cronjob withings-ingest -p '{"spec":{"suspend":false}}'
   kubectl -n health get cronjob withings-ingest
   kubectl -n health create job --from=cronjob/withings-ingest withings-manual
   kubectl -n health logs job/withings-manual
   ```

   `SUSPEND` must read `False`.

Losing the file costs the credential and nothing else: the resume point is in the bucket, so a re-authorization picks up where the data ends rather than replaying the account.

### Suspect group flags

The MCP tool `flag-suspect-withings-group` accepts one canonical positive decimal `grpid` and writes `withings_suspect,grpid=<id> status="pending"` to the infinite-retention `withings_flags` bucket. InfluxDB assigns the timestamp. The group remains visible. The agent flags it when it spots the suspect reading and tells the operator which group to correct or reassign in Withings; a source-present group remains pending across runs, even when its local points have disappeared. Each captured marker becomes `status="resolved"` at its original nanosecond timestamp only after safe reconciliation.

Normal ingest still writes its 15-minute delta first. With pending flags, it makes one full-account Withings `getmeas` request from 2009, plus pages if needed, against the application's 120-requests/minute limit. It validates the whole answer, then requires source dates strictly before and after **every** local time for an absent ID. An empty, malformed, short, or one-sided answer cannot delete; a documented future retention floor would also rule out IDs at or before that floor. Once the flagged ID passes, ingest checks local siblings sharing its exact `_time` and real `deviceid` against the same complete source response; `deviceid=unknown` does not identify siblings. It deletes each absent, bracketed sibling by its own `withings_measure_group` and `grpid` predicate with a zero-point confirmation, before deleting the flagged ID; source-present or unbracketed siblings remain, with fixed reasons in the pod log. Siblings get no flag markers, and only the flagged ID's captured markers resolve. No flags means no full-account request.

**Operator gates:** Before the first `op run` render, diff, or apply for this change, the operator runs `make health-influx-bucket-bootstrap BUCKET=withings_flags` in a plain terminal and stores its printed token at `op://Homelab/health-influxdb/withings_flags-token`. Agents do not run that command or inspect token values; check only that the field and bucket exist. Before hand-writing a pending marker or forcing a reconciliation Job for a real group, show the operator every local sibling's `grpid`, `deviceid`, and field keys at the target time, without values. Obtain separate approval naming the flagged `grpid` and covering its exact-time, same-device siblings **only if each independently passes the source gate**. The rollout's specific approval and read-only sibling listing are recorded in the implementation plan and ledger.

`failure=verify` means queue read, full Withings check, local or sibling query, delete, confirmation, or status write failed; read the pod log's fixed reason and ID. Each deleted or kept sibling is named there, so the pod log records what that run removed. A repeat failure on every run can be a malformed marker, which requires manual queue cleanup while ingest is suspended. The commands below take a canonical ID; do not interpolate a malformed tag into them. A log saying `INFLUX_FLAGS_TOKEN is unset` is Secret wiring after the ordinary ingest write, rather than a source fault. A source-present or safely unbracketed ID is an ordinary pending result and leaves the monitor up.

### Remove a mistaken flag

A mistaken flag may already be absent at Withings, so prevent an overlapping reconciliation before touching the queue. Confirm `deploy/influxdb` still names the InfluxDB workload, set `GRPID` to the observed canonical ID, then suspend ingest and wait until `ACTIVE` is zero:

```bash
GRPID='REPLACE_WITH_CANONICAL_GRPID'
kubectl -n health get deploy influxdb
kubectl -n health patch cronjob withings-ingest -p '{"spec":{"suspend":true}}'
kubectl -n health get cronjob withings-ingest
```

Query that exact ID. The command prints only flag status and time, never body measurements or the admin token; its token expands inside the pod's single-quoted shell:

```bash
kubectl -n health exec deploy/influxdb -- sh -c '
  influx query -o cynexia -t "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN" --raw \
    "from(bucket: \"withings_flags\") |> range(start: 1970-01-01T00:00:00Z, stop: 2262-04-11T23:47:16Z) |> filter(fn: (r) => r._measurement == \"withings_suspect\" and r.grpid == \"$1\") |> keep(columns: [\"grpid\", \"_time\", \"_value\"])"' sh "$GRPID"
```

Confirm the ID in the output. Delete only the queue measurement and tag:

```bash
kubectl -n health exec deploy/influxdb -- sh -c '
  influx delete -o cynexia --bucket withings_flags \
    --start 1970-01-01T00:00:00Z --stop 2262-04-11T23:47:16Z \
    --predicate "_measurement=\"withings_suspect\" AND grpid=\"$1\"" \
    -t "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN"' sh "$GRPID"
```

Repeat the exact query above and require zero rows. Only then unsuspend:

```bash
kubectl -n health patch cronjob withings-ingest -p '{"spec":{"suspend":false}}'
kubectl -n health get cronjob withings-ingest
```

`SUSPEND` must read `False`. The flag delete never targets the health measurement. Removing a source-present flag with no local points uses this same procedure.

### Recover from a bad group delete

Suspend ingest and choose a **native backup taken before the bad delete**; it holds the full flag bucket. Stage `withings` and `withings_flags` from that **same backup set** under new bucket names, because `influx restore --bucket` cannot write into existing buckets. For one wrongly deleted group, first filter the staged `withings_measure_group` points by the exact `grpid` and copy only that group's fields, times, and tags back to the live `withings` bucket with Flux `to(bucket: "withings")`; check the restored point count before resuming ingest. This keeps the live bucket ID and tokens. For broader loss, plan bucket replacement with the operator: replacing either live bucket changes its ID and requires a fresh scoped token in 1Password and an apply. A line-protocol export covers only eight days, so it is not the primary recovery copy for old points or flags. [InfluxDB's scoped restore rules](https://docs.influxdata.com/influxdb/v2/reference/cli/influx/restore/) explain the existing-bucket refusal.

Only if no pre-delete native backup remains may the operator choose the last resort: delete the entire `withings_measure_group` measurement and let the empty resume query re-backfill from `FIRST_RUN_START`. That **permanently loses every locally kept group no longer at Withings**. After recovery, check resolved flag IDs against restored `withings` points and re-flag any overlap for a fresh source check. Do not combine `withings` and `withings_flags` copies from different backup times.

## Garmin re-authentication

The `garmin-grafana` Deployment logs in to Garmin Connect with the token cache on the `garmin-tokens` PVC.
A token lasts about a year, and only the interactive login pod below can write a new one, because the account uses multi-factor authentication by SMS.

### An MFA SMS does not mean the token has expired

The Deployment carries no Garmin credentials, and that is deliberate.
The fetch script catches connection errors and authentication errors from the token login in one clause, and on either one it falls back to a credential login.
With `GARMINCONNECT_EMAIL` and `GARMINCONNECT_BASE64_PASSWORD` in the environment, that fallback ran without a pause: Garmin accepted the password, sent the operator an MFA SMS, and the script died at the code prompt because a pod has no terminal.
Between September 12 and September 29, 2026 the pod restarted ten times on transient errors and sent ten SMS codes, while the token stayed valid the whole time.
Without credentials the fallback fails at the e-mail prompt, before it reaches Garmin, and the restart retries the still-valid token.

So when SMS codes arrive, first find out whether the token is still valid:

1. Scale the Deployment to 0: `kubectl --context cynexia-homelab -n health scale deploy/garmin-grafana --replicas=0`.
2. Run steps 1 to 2 of the login procedure below.
3. If the log shows `Login to Garmin Connect successful using stored session tokens`, the token is valid. Skip to step 5 of the login procedure.

### Login procedure

The pod manifest is `homelab/health/garmin-login-pod.yaml`.
It is not in the kustomization, so `make apply-homelab` never creates it.
It runs the same image as the Deployment with a TTY, the Garmin credentials from the `health-garmin` Secret, and `enableServiceLinks: false`, which the manifest's header explains.

Before you start, scale the Deployment to 0 and commit `replicas: 0`, because `make apply-homelab` resurrects any uncommitted scale-down.

1. Create the pod:

       kubectl --context cynexia-homelab apply -f homelab/health/garmin-login-pod.yaml

2. Attach to it in a real terminal, not through an agent:

       kubectl --context cynexia-homelab -n health attach -it garmin-login

   The script reads the e-mail and password from the Secret and asks only for the SMS code.
   Type the code and press Enter.
   Wait for the log line that reports a successful login, then for the first `Success : updated influxDB database` lines.
   Press Ctrl-C to detach.

3. Check the token file. It must be dated now and larger than 256 bytes:

       kubectl --context cynexia-homelab -n health exec garmin-login -- ls -l /home/appuser/.garminconnect/

4. Delete the pod:

       kubectl --context cynexia-homelab -n health delete pod garmin-login

5. Set `replicas: 1`, commit, and apply.
6. Confirm the new pod reports `Login to Garmin Connect successful using stored session tokens` and has 0 restarts after an hour.

Two hazards:

- Garmin rate-limits logins by IP address.
  If the prompt reports a 429 error, wait one hour before you run step 2 again.
  Every credential login sends another SMS, so do not retry in a loop.
- The prompt echoes what you type.
  It must not ask for the password, because the Secret supplies it.
  If it does, the Secret is wrong: stop, and fix it with the procedure below.

### Changing the Garmin password

The `health-garmin` Secret is rendered from two fields of the 1Password item `op://Homelab/health-garmin`: `email` and `b64-password`.
The script wants the password Base64-encoded.
The item also has a plain `password` field, but on September 29, 2026 it was empty: `b64-password` was the only copy of the credential.
After you change the password at Garmin:

1. Store the new plain password in the `password` field of the item, in the 1Password app or with `op item edit`. From then on that field is the source of truth.
2. Derive `b64-password` from it. This reads the plain field, strips the trailing newline that `op read` adds, encodes it, and writes the result back. The password never appears on your terminal:

       op item edit health-garmin --vault Homelab "b64-password=$(op read 'op://Homelab/health-garmin/password' | tr -d '\n' | base64)"

   Use `printf '%s'`, never `echo`, if you encode by hand: a trailing newline inside the Base64 makes Garmin reject the password.
3. Re-render the Secret with `make apply-homelab` before you run the login procedure, because the login pod reads the Secret when it starts.

## Why probes exist here (2026-08-18 Pomerium wedge)

> **Historical.**
> Pomerium was removed 2026-08-22 — this failure mode and its custom probe target no longer exist.
> The section stays because it is why every HTTP-serving workload in this namespace carries probes.

Do not strip the liveness/readiness probes on the health workloads: they were added in response to a real, silent 18.5-hour outage.

On **2026-08-18 at 20:57Z** the Pomerium pod (all-in-one, v0.33.0) stopped serving HTTP entirely while its container stayed `Running`/`Ready` with **0 restarts for 12 days**.
Its control-plane goroutines kept running — the identity-manager logged "updating user info" every 10 minutes throughout — but every request, including Pomerium's own `/.well-known/*` endpoints, timed out having returned zero bytes.
This was verified from inside the cluster against the Service, so it was not a tunnel or edge problem; the MCP sidecar upstream was healthy the whole time.

Nothing noticed for 18.5 hours, because the `pomerium` container had no liveness or readiness probe: Kubernetes considered a process that answered no requests to be healthy, and this namespace's scheduled checks watch *data freshness*, not the auth proxy.

A `kubectl rollout restart` restored service immediately — 401 in 0.86s afterwards versus a 20s hang before.
**Root cause of the wedge itself is not established**; treat it as unknown rather than assuming a specific Pomerium bug.
The lesson that *is* established is the failure mode: process-alive is not service-alive, so anything in this namespace that serves HTTP needs a probe that actually exercises an HTTP endpoint.

### The probe target is deliberately not the documented one

Pomerium's liveness probe here is **`/ping` on :80**, not the `/healthz` on :28080 that Pomerium's docs and its Ingress Controller use.
This is not an oversight, and "correcting" it re-creates the blind spot:

- `:28080` is a plain Go listener with **Envoy nowhere in its path**.
  Its `envoy.server` field is a ≤30s-stale cache of the Envoy admin thread reporting lifecycle state LIVE — which it was for all 18.5 hours.
  The documented probe would have stayed green throughout.
- `:80/ping` traverses listener → worker → HTTP connection manager → ext_authz → control-plane cluster: the exact path that returned zero bytes.
  It answered 200 in 6.7 ms unauthenticated when tested, on Envoy's catch-all vhost, so the probe needs no `host:` field (kubelet dials the pod IP).
- Readiness on `:28080/readyz` is kept as a *complement*, catching databroker/config-sync failures `/ping` cannot see.
  It required adding `health_check_addr: :28080` to the ConfigMap — the default `127.0.0.1:28080` is unreachable by kubelet, which also makes the upstream example probe broken as written.
- A startup probe on `/startupz` (5-minute budget) keeps the tight liveness (`periodSeconds: 15`, `failureThreshold: 4` ≈ 60 s to restart) from firing during databroker sync.

Full policy and the cross-cluster probe inventory: [monitoring.md](monitoring.md).

**Upstream status:** this failure matches no known issue across Pomerium v0.32–v0.34 (searched issues and merged PRs for unresponsive/stuck/hang/deadlock/goroutine-leak/MCP-hang, plus every issue opened since 2026-01-01).
It may be unreported.
One **unconfirmed** hypothesis worth attaching if it recurs: v0.33 added an ext_proc filter for MCP response interception, enabled per-route on MCP routes, opening a gRPC stream per MCP request with `MessageTimeout` = 10s and **no `failure_mode_allow`** — a stream leak there is a plausible resource-exhaustion path on an MCP-only deployment.
There is no evidence that is what happened.
Pre-restart logs and the pod description are in the 2026-08-18 session scratchpad for comparison.

## Grafana Cloud over Private Datasource Connect

`homelab/health/pdc-agent.yaml` runs the Grafana Cloud PDC agent, one single-replica Deployment in the `health` namespace.
It opens one outbound SSH tunnel to Grafana Cloud and holds it there.
Grafana Cloud sends a datasource query down that tunnel, the agent forwards it to the InfluxDB Service, and the rows come back the same way.
Nothing listens in the cluster: no Service, no Ingress, no container port, no inbound firewall rule.
The health data never leaves the cluster except as the result of a query somebody ran.

### The restriction is the security boundary

The agent's args carry `-ssh-flag=-o PermitRemoteOpen=influxdb.health.svc.cluster.local:8086`.
That tells the ssh client to refuse a remote forward to any other host or port, so a stolen agent credential reaches InfluxDB and nothing else in the cluster.
Each `args` element reaches ssh as one argv element with its spaces preserved, so the flag needs no quoting beyond being one list entry.
More hosts, if this ever fronts a second datasource, go space-separated inside that same single value.

A datasource whose URL is anything but exactly `influxdb.health.svc.cluster.local:8086` fails **Save & test** in the cloud UI while the pod log stays clean.
That is the restriction working, not a fault.

### Credentials

All three live on the 1Password item `op://Homelab/health-pdc`. Two reach the pod as a `secretKeyRef` into the `grafana-pdc-agent` Secret; the third rides in the args.

| Reaches the pod as | 1Password field | Tier |
|---|---|---|
| Secret key `token` | `grafana-pdc-token-secret` | secret — a tunnel into this cluster; disclosure means the honesty box **and** a rotation |
| Secret key `cluster` | `grafana-pdc-cluster` | identifier |
| the `-gcloud-hosted-grafana-id=` arg | `hosted-grafana-id` | identifier |

The hosted Grafana id is in the args rather than the Secret, and that is forced rather than chosen.
It is all digits; kustomize drops quotes it does not need, so `hosted-grafana-id: "${VAR}"` renders as `hosted-grafana-id: 12345`, which the API server rejects because `stringData` takes strings only.
A block scalar and an explicit `!!str` tag are both normalized away by kustomize too, so nothing in the source manifest can prevent it.
Written as one `flag=value` arg the rendered scalar is a string whatever the id holds.
The id is a tier-3 identifier and the agent prints it to its own log, so the pod spec is a fine place for it; only the committed repo has to stay clear of it.

`cluster` is the PDC network's cluster string, for example `prod-eu-west-2`, read off the PDC network page in the Grafana Cloud UI.
The same item also holds `grafana-pdc-token-id`, `grafana-pdc-instance-id` and `grafana-cloud-admin-token`, and this design uses none of the three.
They are named here so the next reader does not have to re-derive which field is the `-cluster` value.

The agent writes an ephemeral SSH key into `$HOME/.ssh/grafana_pdc` on every start and keeps nothing else.
Its manifest uses `grafana/pdc-agent:latest` under the full keel annotation set.
The floating-runtime rules in `renovate.json` prevent Renovate from proposing a digest pin against that tag.

### What watches it

The agent carries **no probes, by policy**.
It serves no traffic, so readiness gates nothing, and the one failure a liveness probe could see — a dropped tunnel — is one the agent's own reconnect already repairs, so a restart is not the remedy.
A NoData or Error alert on a query through the tunnel is what watches it instead, and that one alert covers the agent, the tunnel and InfluxDB together.
Triage: [monitoring.md](monitoring.md).

Start triage at the pod log:

```bash
kubectl -n health logs deploy/pdc-agent --tail=50
```

An authentication or permission error means the token or the cluster string is wrong — fix the 1Password field, not the manifest.
A `Permission denied` on the key path means `HOME` and the `emptyDir` mount path disagree.
The log prints the cluster string and the hosted Grafana id, which are identifiers rather than secrets.
If it ever prints the token, add an identifier-only row to `secrets-to-rotate.md`.

### Cloud-side runbook

Do these steps in the Grafana Cloud UI.
Create the PDC network first if it does not exist: **Connections** > **Private data source connections**.
Put its token and ids on the `op://Homelab/health-pdc` item before you apply the cluster manifests.

1. Create datasource `InfluxDB-Flux` on the PDC network.
   Set type `influxdb` and query language **Flux**.
   Set URL `http://influxdb.health.svc.cluster.local:8086`.
   Set organization `cynexia` and default bucket `apple_metrics`.
   Take the token from `op://Homelab/health-influxdb/read-token`.
2. Create datasource `Garmin-InfluxDB` on the PDC network.
   Set type `influxdb` and query language **InfluxQL**.
   Use the same URL.
   Set user `garmin`, database `GarminStats` and HTTP method **GET**.
   Take the password from the `op://` path that `.env.tpl` gives for `HEALTH_INFLUX_GARMIN_V1_PASSWORD`.
3. Click **Save & test** on each datasource.
   Both must go green.
4. Render one dashboard panel against either datasource.
   The panel must show data.
5. Create one alert rule that evaluates every 5 minutes.
   Query the `withings` bucket over the last 30 days in Flux, limited to one row.
   Alert on **NoData** and on **Error**, after 10 minutes.
   Route it to the stack's default contact point.

Both datasources reproduce the self-hosted ones exactly, so existing queries port unchanged.
Available buckets: `apple_metrics`, `apple_workouts`, `garmin`, `cloudflare`, `withings`, `withings_flags` (internal queue state).

## Monitoring

Four uptime-kuma **push** monitors; tokens in 1Password item `health-healthchecks`.
Three of them replaced four healthchecks.io checks on August 26, 2026 — the two ingest checks merged, because one CronJob checks both buckets in one process and two monitors would have been one signal counted twice.
The names were kept so the estate reads as one inventory across the change.
`withings-ingest` replaced nothing; it was created on September 2, 2026 for new scheduled work.
Live monitor table and current settings: [uptime-kuma.md](uptime-kuma.md#monitor-list).

| Monitor | Interval / retry | Signals failure by |
|---|---|---|
| `health-garmin-and-apple-ingest` | 1d / 12h | silence |
| `health-influx-backup` | 1d / 6h | **a `down` push from an EXIT trap** |
| `homelab-cloudflare-analytics` | 1h / 2h | **a `down` push from the exit path** |
| `Withings-ingest` | 30m / 15m | **a `down` push from the exit path** |

**`health-garmin-and-apple-ingest` signals failure by silence; the other three do not.**

- `influx-backup` pushes `up` or `down` from an EXIT trap, so a failure is DOWN within a minute and is distinguishable from a never-scheduled run.
  It did not always: the report used to be the script's last statement under `set -eu`, so a failing prune, a missing ConfigMap key or a dead influxdb pod produced *exactly nothing* until the silence bound expired some 30 hours later.
  The accepted cost of the conversion is that a transient fault — an influxdb pod mid-restart when `kubectl exec` lands — now alerts instead of self-healing into silence.
  The heartbeat carries `verdict=` and `buckets=n/m`; the pod log's `detail:` line carries every size and prune count.
  `ttlSecondsAfterFinished` is 48h so the Job's own logs outlive a weekend.
- `ingest-freshness` (every 6h) pushes `up` **only when BOTH buckets hold InfluxDB data less than 24h old**, and pushes nothing at all otherwise — so a real ingest gap surfaces as an absent heartbeat instead of being masked by an unrelated cron firing on schedule.
  It **always exits 0 on purpose**: the signal is the absent push, not a failed Job.
  Do not "fix" it into a non-zero exit, and do not give it a `down` path — that would trade a 36-hour tolerance for a 6-hour one on a signal that depends on the operator syncing a watch.
  Every `up` push carries `apple_age_h=` and `garmin_age_h=`, which is the merged monitor's only per-path resolution: the last message before the silence names which bucket was ageing.
  The pod log carries the full per-bucket verdict and keeps "stale" apart from "query failed", which the monitor's one bit cannot.
- `cloudflare-analytics` (hourly) is Python and pushes `up` on rc 0 and `down` otherwise, the unrecoverable-gap path included, so a failure is distinguishable from a never-scheduled run without waiting for the silence bound.
  Pushes are best-effort and can never fail the job.
- `withings-ingest` (every 15 minutes) is Python on the same contract: `up` on rc 0, `down` otherwise, one push per run, never silent. `msg` carries `verdict=` from `ok|failed`, `groups=`, `points=` and, on a failure, `failure=` from a six-member enum naming the stage that died — `resume` and `write` are InfluxDB, `refresh` and `fetch` are Withings, `token_persist` is the volume, and `verify` is suspect-flag reconciliation — plus `exception=` after it on an unhandled error.

**There is no `/start` equivalent on the push API, and none of these four has one.**
A push is a heartbeat carrying a status, so `activeDeadlineSeconds` is the whole of the hang bound and the monitor's interval plus retry is the silence bound.

All four are bounded by `timeZone: "UTC"` and `activeDeadlineSeconds` (3600 for `influx-backup`, 300 for `ingest-freshness`, 1200 for `cloudflare-analytics`, 600 for `withings-ingest`) — with `concurrencyPolicy: Forbid` and no deadline, one hung run blocks every subsequent run with nothing alerting.
`influx-backup` sets `startingDeadlineSeconds: 3600`, `cloudflare-analytics` 1800 and `withings-ingest` 600; `ingest-freshness` deliberately does not, since it runs again in six hours.

This namespace's monitors watch **data freshness**, not the edge — which is why the 2026-08-18 Pomerium wedge went unnoticed (that proxy has since been removed).
External availability of `mcp.cynexia.com` and the other tunnel hostnames is layer 3, in [uptime-kuma.md](uptime-kuma.md#the-cloudflare-access-trap).

## Secret rotation

Per `health-*` 1Password item: edit the item → `make apply-homelab` → restart the consuming pod.
**No `direnv reload` step**: secrets are resolved per command by `op run` at apply time, so nothing is cached in your shell to refresh (reload only matters if `OP_SERVICE_ACCOUNT_TOKEN` itself changed).
See [apply-workflow.md](apply-workflow.md#rotating-a-secret).

InfluxDB tokens specifically: mint the replacement with `make health-influx-bucket-bootstrap BUCKET=<name>` for a bucket ingest token, or with the recorded `influx auth create` line above for the shared read token, then update 1Password, apply, and delete the old auth server-side.

If a real secret value is ever disclosed, log it in `secrets-to-rotate.md` at the repo root — see the honesty-box rule in `AGENTS.md`.

## Known state

**Verified working 2026-07-26:**

- The Claude.ai connector — read queries succeed, and a write probe correctly 403s (the MCP read-token has no write scope; server-log-verified).
- The HAE ingest path: `https://hae.cynexia.com/api/healthautoexport/v1/influxdb/ingest?target=iphone-rob`, bearer token `op://Homelab/health-hae/auth-token`, JSON, Batch Requests ON for large exports.
  Hourly aggregates cover 2020–2025, raw data from 2026-01-01.
  Keep the same URL and tags on every export or you get duplicate series.

**Verified working 2026-08-22:** the Access Managed OAuth path — unauthenticated `GET /mcp` 401s at the edge with a `resource_metadata` pointer, and the advertised discovery chain serves Access metadata with a `registration_endpoint`.
The claude.ai connector is reconnected through the one-time-PIN flow and verified 2026-08-22: reads return data.

**Resolved 2026-08-23:** the Hermes registration failure open on 2026-08-22 had two causes, fixed on successive days: the missing DCR allowlist entry for the Hermes callback (fixed 2026-08-22), then the IP-bypass Access policy suppressing the 401 that bootstraps the OAuth flow (fixed 2026-08-23 by the bypass-policy split — see [MCP behind Cloudflare Access](#mcp-behind-cloudflare-access)).

**Withings, authorized 2026-09-02:** a Public API integration in the Withings Developer Dashboard's **Development** environment, redirect URI `https://withings.cynexia.net/oauth-callback`, scope `user.metrics,user.activity`.
The refresh token lives a year and every successful run renews it.

**Tech debt / deferred:**

- Garmin points can't carry a `person` tag (upstream limitation of the v1-compat write path); Apple points get a hardcoded `person=rob` static tag instead of a real multi-person model.
  The Phase 2 facade / person-registry design is expected to absorb this.
- Cloudflare Access service-token in front of the tunnel hostnames (the bearer token plus the Access app's email policy suffices for now; also the path to true end-to-end `Data MCP` monitoring — see [uptime-kuma.md](uptime-kuma.md)).
- More Grafana Cloud alert rules (Phase 3, pending data accumulation).
- PSA hardening from `baseline` to `restricted`.
