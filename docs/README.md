# Documentation

Operational documentation for this repo.
`AGENTS.md` at the repo root holds the rules and conventions in short form.
Everything cluster-specific or procedural lives here, together with the reasons and incidents behind each rule.

## Documents

| Document | Covers |
|---|---|
| [operations/omni-access.md](operations/omni-access.md) | **Start here on a new machine.** Bootstrapping omnictl/kubectl/talosctl from zero, where omniconfig and SideroV1 keys land, Omni/talosctl troubleshooting |
| [operations/apply-workflow.md](operations/apply-workflow.md) | Secret pipeline end to end, full Makefile target reference, the guard rules, branch and merge discipline, secret tiers and the honesty box, Talos config patches, Tailscale bootstrap, why `apply` always says `configured` |
| [operations/homelab.md](operations/homelab.md) | Homelab cluster: platform stack, namespaces/workloads, NFS and storage, node network, DNS/Route53, encryption at rest, operational gotchas |
| [operations/homelab-health.md](operations/homelab-health.md) | The `health` namespace: ingest pipeline, image update modes, InfluxDB bootstrap, backups/restore, Garmin re-auth, monitoring, probe rationale |
| [operations/vps.md](operations/vps.md) | VPS cluster: shape, workloads, Cloudflare tunnel/Access, DB decisions, backups |
| [operations/monitoring.md](operations/monitoring.md) | How failures get noticed: the triage table, probe policy and inventory, CronJob deadlines, the backup verification gates, the healthchecks.io checks that remain and how to list them live, the uptime-kuma push monitors and how to list them live, the disclosure rules for both, and what none of it catches |
| [operations/uptime-kuma.md](operations/uptime-kuma.md) | Monitor standards and departures, UI and live database access, Cloudflare Access and push-path bypass, request logs |
| [operations/hindsight.md](operations/hindsight.md) | The `hindsight` namespace: the self-hosted memory backend for the Hermes profiles — topology, auth, the extraction LLM and its provider, the canary, upgrade and restore runbooks, the restore drill, key rotation, and the removal path |
| [operations/estate-updates.md](operations/estate-updates.md) | How the estate gets patched: floating workloads, the pinned-image exception, Renovate scope, status checks and the image workflows, the Talos/Kubernetes version ledger, remote-base bumps and Omni etcd backups; the interactive session is the `/update-estate` skill |
| [operations/hermes-vm.md](operations/hermes-vm.md) | The Hermes VM itself: lingering, triaging a DOWN `hermes-app-alive`, installing the kept components, `unattended-upgrades` with its automatic reboot, what the daily check does not watch, the trade the in-gateway cron job makes, the docker terminal sandboxes with their managed scope and per-profile mounts, the runbook for creating a profile, and the VM's own facts |
| [operations/hal-daily-check.md](operations/hal-daily-check.md) | Hal’s 09:00 house check: end-to-end flow, explicit reply actions, morning and assessment mail, card retries, state, diagnostics, trials and code rollback from git |
| [operations/safer-web-reader.md](operations/safer-web-reader.md) | The quarantined web-reader profile and its completion broker: the four-tool surface, the envelope contract, the deployed configuration baseline, and its verification record |
| [operations/github-mirror.md](operations/github-mirror.md) | GitHub mirrors and JSON exports, B2 key separation, heartbeat verdicts, initialization, restore, cutover and unhide runbooks |
| [operations/ha-databricks-export.md](operations/ha-databricks-export.md) | One-off sensor-history export to a Databricks raw volume: privacy exclusions, date-range reruns, verification and deletion |
| [operations/agent-teams.md](operations/agent-teams.md) | **Read before dispatching any agent or subagent.** Agent-team roles, dispatch rules, worktrees, loop limits, escalation, access, design and scope rules, messages to the operator, documentation rules and Herdr commands |
| [operations/adsb-pi.md](operations/adsb-pi.md) | The ADS-B feeder Pi, outside both clusters: what runs on it, the feeder identity files, backup, the rebuild runbook and the heartbeat wiring |
| [operations/nut-pi.md](operations/nut-pi.md) | The NUT UPS Pi: SNMP polling, CGI status page, canonical configuration and 1Password references, rebuild, upgrade heartbeat, monitor authentication and automatic reboot |
| [operations/plant-display.md](operations/plant-display.md) | The plant-watering picture on the three e-ink screens, outside both clusters: the Home Assistant dashboard, Threshold helpers and tag automation, the TRMNL HA app schedules, how to change a limit or a label, its sharp edges and removal |

Design documents and implementation plans are local-only under the gitignored `docs/superpowers/` tree (`specs/2026-04-11-talos-homelab-rebuild-design.md`, `plans/2026-04-11-talos-homelab-rebuild.md`).
They are not part of this tree.

## Repo layout

`AGENTS.md` carries a shortened copy of this tree.

```
kubernetes_config/
├── .envrc                    # direnv entrypoint (loads 1Password-backed vars)
├── .env.tpl                  # op-template with VAR=op://... lines (committed; no real secret values)
├── Makefile                  # build/diff/apply per cluster + secret and bootstrap helpers
├── renovate.json             # scoped to both clusters; floating channels excluded, alpine/k8s pinned
├── secrets-to-rotate.md      # honesty box for disclosed secret values (identifiers only)
├── docs/                     # operational documentation (docs/superpowers/ is gitignored)
├── .github/workflows/        # signed PR image builds: InfluxDB MCP, Ente export and reviewer sandbox
├── homelab/                  # Talos homelab cluster
│   ├── kustomization.yaml    # top-level: bootstrap + secrets + workloads + backup + health + ops + hindsight
│   ├── talos/                # Omni ConfigPatches resources (applied via `make apply-talos`)
│   ├── bootstrap/            # platform: namespaces (with PSA labels), local-path, NFS CSI, cert-manager, traefik, keel, cloudflared
│   ├── workloads/            # application workloads (one file per service, --- separated, no ns override)
│   ├── secrets/              # Secret manifests with ${VAR} envsubst placeholders
│   ├── ente-image/           # Ente CLI and Kopia image inputs and tests
│   ├── health/               # health-data pipeline (floating except the alpine/k8s backup toolbox)
│   │   ├── scripts/          # job scripts as real files + their tests; mounted via configMapGenerator
│   │   └── mcp/              # build inputs for the InfluxDB MCP image (Dockerfile, pinned package, lockfile, --import hook)
│   ├── ops/                  # cluster-wide operational jobs (the daily Renovate update watcher)
│   │   └── scripts/          # same pattern: real files + tests, via configMapGenerator
│   ├── hindsight/            # Hindsight memory backend for the Hermes profiles (floating; alembic migrates on startup)
│   │   └── scripts/          # nightly pg_dump + the 15-minute canary; mounted via configMapGenerator
│   └── backup/               # restic init Job + nightly CronJob (hostPath /var/mnt/ssd/local-path-provisioner)
├── vps/                      # Hetzner Talos cluster, same sub-layout (bootstrap/secrets/workloads/backup/ops/talos)
├── hermes-vm/                # files that live on the hermes VM, not in a cluster
│   ├── scripts/              # alive/refresh jobs, Hal daily/reply scripts, reviewer sweep and profile docker setup
│   ├── etc/                  # unattended-upgrades config + the two apt timer drop-ins + the managed-scope hermes config (/etc/hermes/config.yaml)
│   ├── plugins/              # safer-reader-broker, hal-daily-check, hal-email-verdict and reviewer-tooling-request
│   ├── profiles/             # Hal persona snapshot; canonical SOUL.md for other profiles
│   └── skills/               # canonical copies of promoted Hermes skills (untrusted-web-content-analysis)
├── nut-pi/                   # canonical NUT Pi configuration; secrets resolved from its own .env.tpl
│   ├── etc/                  # NUT configuration, update/report/reboot policy and the two apt timer drop-ins
│   └── scripts/              # hc-mail sendmail replacement and its routing test
├── scripts/                  # repo-level helpers (karakeep tags, FreshRSS WebSub status, the check-* guards, reauth.sh)
├── legacy-microk8s/          # frozen reference copies of the old microk8s manifests
└── no_longer_used/           # retired manifests kept for reference
```

## Legacy reference

`legacy-microk8s/` contains the original flat-layout microk8s manifests and `no_longer_used/` holds retired manifests.
Both are **frozen reference only** — do not add new files to either.
`legacy-microk8s/` exists to be deleted: remove it once the Talos rebuild is fully operational and nothing is still cross-referenced out of it.
`README.md` at the repo root now describes the current Talos clusters (corrected 2026-08-28; it long described the retired microk8s/rancher setup).
