# Hindsight: the memory backend for the Hermes profiles

Hindsight is a self-hosted memory store.
The Hermes agent profiles on VM 103 send it what they learn and ask it what they know; it extracts memories with a cheap API model and retrieves them with embeddings and a reranker that run locally, inside the cluster.
It lives in its own `hindsight` namespace on the homelab cluster, reachable only from the LAN and Tailscale.

Everything here assumes the `cynexia-homelab` kubectl context.
The manifests are `homelab/hindsight/`; the secrets are `homelab/secrets/hindsight.yaml`.

## What is running

| Piece | Where | Notes |
|---|---|---|
| API, with the worker in-process | `deploy/hindsight`, container `api`, port 8888 | The **full** image, not `-slim`: it bundles the embedding and reranking models, so recall never leaves the cluster |
| Control plane (admin UI) | the same Pod, container `control-plane`, port 9999 | Optional by design. It talks to the API over `localhost`, so the hop never crosses the pod network |
| PostgreSQL with pgvector | `deploy/hindsight-postgres`, port 5432 | Manifest selects `pgvector/pgvector:pg17`; data is on a `local-path` PVC |
| Nightly dump | `cronjob/hindsight-pg-dump`, 02:15 UTC | The recovery artifact |
| Canary | `cronjob/hindsight-canary`, hourly | The only thing that notices a broken write path |

Two hostnames, both resolving to the LAN address `10.100.0.100` in Route53: `hindsight.cynexia.net` is the API — what Hermes talks to — and `hindsight-ui.cynexia.net` is the admin console.
Neither is exposed publicly, and neither should become so through Traefik: if that is ever wanted, the precedent in this estate is a Cloudflare Access app on a dedicated tunnel.

## Why it is built this way

**Recall works when the internet does not.**
The full image runs `BAAI/bge-small-en-v1.5` and `ms-marco-MiniLM-L-6-v2` on the CPU, so searching memory is pure local work.
Only *writing* a memory touches the paid model.
A revoked API key or a provider outage therefore degrades this to a read-only memory rather than to no memory at all — which is why the extra several gigabytes of image are worth carrying.

**Authentication is on, from the first apply.**
Hindsight's default is no authentication at all and it has no per-bank access control, so an unauthenticated server would let any device on the LAN or the tailnet read and rewrite every memory.
The API validates a tenant API key; the control plane presents the same key to the API and is itself behind its own access key, because it is a full read/write admin console — retain, delete, bank delete, import and export — and not a viewer.

**Isolation between profiles is logical, not cryptographic.**
Every operation is scoped to a bank, and banks never share memories, so the `emh` profile writing to `hermes-emh` cannot reach another profile's `hermes-<name>`.
But one tenant key spans every bank.
That is accepted because every profile belongs to the same operator.
If that ever stops being true, the escalation is a custom tenant extension keyed per bank, not a Traefik middleware.

**Updates follow floating channels.**
The API and control-plane manifests select `latest`; PostgreSQL selects `pgvector/pgvector:pg17`.
Both Deployments carry the full keel annotation set and use `imagePullPolicy: Always`.
The dump CronJob selects `postgres:17-alpine`, and the canary selects `curlimages/curl:latest`.
Both CronJobs pull on every run and carry no keel annotations.
Hindsight migrations are forward-only.
The accepted recovery point is the nightly logical dump captured by restic; restoring it loses later memories.

## The extraction LLM

Retain, reflect and consolidation are the only paths that leave the cluster.
They call one OpenAI-compatible chat endpoint; embeddings and reranking run locally inside the full image and nothing in this section touches them.

| | Value |
|---|---|
| Provider | `openai` — hindsight's name for the OpenAI *wire format*, not for the company |
| Base URL | `https://api.deepinfra.com/v1/openai`, as `HINDSIGHT_API_LLM_BASE_URL` |
| Model | `zai-org/GLM-5.3-Flash`, as `HINDSIGHT_API_LLM_MODEL` |
| Key | `op://Homelab/deepinfra/api_key`, reaching the Secret's provider-neutral `llm-api-key` through `HINDSIGHT_DEEPINFRA_API_KEY` |
| Price | $0.075 in / $0.25 out per million tokens on September 3, 2026, under a standing 50% promotion nobody here controls; budget against the standard $0.15 / $0.50 |

**Privacy is why it moved from OpenAI's `gpt-4o-mini`, on September 3, 2026.**
Every retain hands the model the agent's raw conversation text, so whoever serves it sees everything the profiles are told.
DeepInfra states it does not store or train on inference inputs and outputs without explicit consent.
That is the reason that decided it; the lower price is a bonus.

**`provider: openai` is correct and must stay.**
Hindsight has no separate `openai-compatible` provider value — `openai` plus a custom base URL is the documented way to drive any OpenAI-compatible endpoint, and the provider switches from `max_completion_tokens` to the widely supported `max_tokens` as soon as a non-Azure base URL is set.
Give the base URL its full path: nothing appends `/v1` for this provider.

**Consolidation and reflect follow the primary LLM and have no configuration of their own.**
The `HINDSIGHT_API_CONSOLIDATION_LLM_*`, `_RETAIN_LLM_*` and `_REFLECT_LLM_*` families all exist, and all of them resolve with `or None` and fall back to the primary settings.
Leaving them unset is what keeps a provider switch at two env lines instead of eight, and it was confirmed live: consolidation calls appear under the new model within minutes of the rollout, with nothing set for them.

**Structured output takes the soft path, which is why no stricter model was needed.**
`HINDSIGHT_API_LLM_STRICT_SCHEMA` defaults to false, so hindsight appends the JSON schema to the prompt and sends `response_format: {"type": "json_object"}`, then strips code fences and reasoning tags before parsing and retries the whole call on a parse failure.
Probed against DeepInfra before the switch: valid JSON, `finish_reason: stop`, and a `reasoning_content` field that came back empty or near-empty.
GLM-5.3-Flash therefore needs no `HINDSIGHT_API_LLM_REASONING_EFFORT=none`.
If a future model does emit a thinking block, that variable is the first knob and `HINDSIGHT_API_LLM_EXTRA_BODY` is the second.

**The thinking-token multiplier this switch was checked for did not appear.**
Measured from the `llm_requests` table across the rollout on September 3, 2026: extraction input tokens were unchanged at about 3,200 per call — 3,350 on `gpt-4o-mini`, 3,226 on GLM-5.3-Flash — and output tokens went *down*, from 902 to 125.
**Treat the output figure as a direction, not a rate.** The Hermes profiles went quiet right after the rollout, so the new model's side of that comparison is three calls, one of them the canary's deliberately empty extraction.
`llm_requests` is where to re-measure once real traffic has accumulated: it records provider, model, scope, status and token counts per call, and a retention sweep prunes it, so take the reading soon after a change rather than weeks later.

    kubectl --context cynexia-homelab -n hindsight exec deploy/hindsight-postgres -c postgres -- \
      psql -U hindsight -d hindsight -tAc "SELECT model, scope, status, count(*), \
      round(avg(input_tokens),1), round(avg(output_tokens),1) FROM llm_requests \
      WHERE started_at > now() - interval '24 hours' GROUP BY 1,2,3 ORDER BY 4 DESC;"

**Rollback is one commit.**
`git revert` the switch commit and `make apply-homelab`, then `kubectl -n hindsight rollout restart deploy/hindsight` if the Secret was the only thing that moved.
`HINDSIGHT_LLM_API_KEY` still resolves `op://Homelab/hindsight/openai-api-key` in `.env.tpl` and is still on both Makefile lists, precisely so that nothing has to be recreated to go back.
One thing to know before doing it: on the day of the switch the OpenAI account had already run out of credits, and 403 of the previous 24 hours' extractions had failed with `429 … You have no credits remaining`.
Rolling back without topping that account up rolls back to a broken write path.

**The canary cannot judge a provider change, and reading it as if it could is the trap here.**
Its sentinel sentence carries no fact worth remembering, so a model may legitimately extract nothing from it: GLM-5.3-Flash returns `{"facts": []}` where `gpt-4o-mini` returned a memory, and the canary still passes green — on the *previous* run's memory, because recall only has to find one result.
To judge a new extraction model, retain a paragraph containing real facts into a scratch bank, count the memory units it produced, and delete the bank afterwards.

**Nothing deduplicates the sentinel.**
Every run adds one memory, so the canary bank grows without bound at 24 a day — it held 253 memory units on September 3, 2026 — and that costs nothing worth acting on because consolidation is windowed at about 7,000 input tokens per run whatever the bank holds, measured the same day.

## Upgrading

Keel follows the configured image channels without a separate update session.
The existing `make hindsight-upgrade` target remains available for an optional additional recovery dump.

```sh
make hindsight-upgrade
```

It asserts the context and CronJob, refuses overlapping dumps, creates a dump Job, and waits up to 15 minutes.
It edits no image reference and applies or merges nothing.
Its printed manual deployment guidance does not govern routine floating-image updates.

The Job's completion is the dump verification.
The dump script checks for at least one `CREATE TABLE` statement and a byte-size floor before publishing.
The target adds no second copy of those assertions.

### Collation checks after a PostgreSQL image move

A floating PostgreSQL image can replace glibc or ICU while retaining databases and indexes built under the old library.
A recorded collation version mismatch can therefore mean incorrect text ordering, not just a stale label.
Check the whole instance after the PostgreSQL image changes:

```sh
kubectl --context cynexia-homelab -n hindsight exec deploy/hindsight-postgres -c postgres -- \
  psql -X -U hindsight -d postgres -c \
  "SELECT datname, datallowconn, datcollversion, pg_database_collation_actual_version(oid) AS actual FROM pg_database ORDER BY datname;"
```

Inspect `postgres` and the templates as well as `hindsight`.
`template0` deliberately has a null recorded version and disallows connections; do not enable it just to clear this field.
On the Alpine PostgreSQL instances, musl supplies no collation version: null/null is not proof that library behavior stayed unchanged.
The cross-cluster audit must inspect ordinary containers **and restartable init containers**; Netdisco's PostgreSQL server is the latter.

Take a fresh readable logical dump before database writes.
For a mismatch, rebuild affected indexes **before** refreshing the recorded version.
A refresh alone validates nothing.
The full database rebuild also covers GIN/trigram indexes that depend on character classification; a text B-tree filter is insufficient.
Do not delete rows if a unique index rebuild fails.
Stop and escalate any rebuild failure before refreshing that database.

The PostgreSQL pod has a **64 MiB `/dev/shm` limit**.
On 12 December 2026, a parallel rebuild requested 63,999,904 bytes with existing shared-memory use and failed with SQLSTATE `53100`.
The data volume still had about 443 GiB free.
The approved retry set `max_parallel_maintenance_workers=0` **on the repair connection only**, retaining the server default of 2.
Do not change the image, manifest or shared-memory mount to repeat this repair.
For the three affected fixed database names, the successful form was:

```sh
(
  set -e
  for db in hindsight postgres template1; do
    kubectl --context cynexia-homelab -n hindsight exec -i deploy/hindsight-postgres -c postgres -- \
      env 'PGOPTIONS=-c lock_timeout=5s -c statement_timeout=10min -c max_parallel_maintenance_workers=0' \
      psql -X -U hindsight -d "$db" -v ON_ERROR_STOP=1 <<SQL
REINDEX DATABASE "$db";
ALTER DATABASE "$db" REFRESH COLLATION VERSION;
SQL
  done
)
```

Send these statements on standard input as shown.
Combining them in one `psql -c` string creates an implicit transaction, which `REINDEX DATABASE` refuses.
A failed command stops this loop; it does not authorize a retry or deletion.
Rebuilds briefly block writes and most new reads of each affected table; no service stop is needed.
The serial Hindsight rebuild took about nine seconds in this repair; allow 1–5 minutes of intermittent memory-service blocking.

Afterwards, reconnect to each affected database and require no warning and matching recorded/actual versions.
Run the existing canary and next dump; require their normal verification and heartbeat results.
The repair rebuilds indexes but does not recompute stored or generated text-search values.
Unused named libc/ICU collation definitions may still carry old versions; inspect dependencies before treating those as another affected object.
This operation does not update the independently versioned pgvector extension catalog below.

The 12 December repair moved `hindsight`, `postgres` and `template1` from 2.36 to 2.41 after rebuilds.
`template0` stayed unchanged.
The read-only audit found no tracked mismatch in VPS Umami (PG16 Alpine) or homelab Netdisco (PG18 Alpine native sidecar).
Their application, `postgres` and template databases all reported null/null, with the musl limitation above.
Fresh custom-format recovery dumps were read completely with `pg_restore --file=/dev/null` before writes and retained privately off-host.
The failed parallel attempt refreshed nothing; the authorized serial retry left the image, persistent settings and vector catalog unchanged.

### pgvector catalog maintenance

An image update replaces pgvector's shared library and SQL scripts, but does not update the database's extension catalog.
Hindsight creates `vector` with a bare `CREATE EXTENSION vector` and never updates it.
Inspect the installed extension's SQL upgrade scripts before updating the catalog.
Update the extension and compare its catalog version with the image's default version:

```sh
kubectl -n hindsight exec deploy/hindsight-postgres -c postgres -- \
  psql -U hindsight -d hindsight -tAc "ALTER EXTENSION vector UPDATE;"
kubectl -n hindsight exec deploy/hindsight-postgres -c postgres -- \
  psql -U hindsight -d hindsight -tAc \
  "SELECT e.extversion, a.default_version FROM pg_extension e JOIN pg_available_extensions a ON a.name=e.extname WHERE e.extname='vector';"
```

The two values must match when it finishes.
pgvector's fixes live in the shared library, so they arrive with the image and are active as soon as the pod restarts — the HNSW vacuuming corruption fix in 0.8.3 among them.
Every upgrade script from `vector--0.8.0--0.8.1.sql` to `vector--0.8.5--0.8.6.sql` is 153 bytes holding only the psql guard line, so across that range the `ALTER` executes nothing and relabels `extversion`.
The `vector--0.8.6--0.8.7.sql` script is 11,833 bytes and contains SQL changes.
The August 28, 2026 maintenance closed a 0.8.1-to-0.8.6 catalog gap.
Keel does not perform this database operation.

**Server and client move independently, and the skew is accepted.**
The VM's `hindsight-client` is never pinned by this estate — see [The client on the hermes VM](#the-client-on-the-hermes-vm) — so a server bump moves the server alone, and the client moves only when hermes-agent's own pin moves.

The API and control plane both select `latest`; publication and polling can temporarily produce version skew.
The API's `/health/live` liveness probe requires version 0.9.1 or later.
The canary's sentinel is not deduplicated; its behaviour is not a reason to retain a version pin.

**PostgreSQL major changes require a dump and restore onto a fresh volume.**
The `pg17` server channel and `17-alpine` dump client keep automatic updates within PostgreSQL 17.

### If the upgrade goes wrong

The nightly dump is the accepted rollback point.
Restore it using [Restoring](#restoring).
Select the known-good image version and remove that workload's keel annotations during recovery.

## The client on the hermes VM

On December 12, 2026, default/emh/hal moved to client plugin **2.0.0**, catalog pin `0aca9f80ec87237756c445ac27bf9e5affdc67fe`, alongside Hermes core 1.0.2.
Each exact candidate scanned safe before native publication. The approved one-use private driver admitted only the new `hindsight-embed>=0.10.3,<2` requirement through native `assume_yes`; installed embed remained 0.10.3.
All three homes set `page_tools=true`, `page_create_tool=false`, `recall_cron=false`, `retain_kanban=false`; bank identities, mirror and recall-sync settings were preserved.
Actual dashboard Memory panels and enabled plugin hubs passed; authenticated reads of hermes/hermes-emh/hermes-hal returned HTTP 200 (the default bank remains empty).
No synthetic verification memory was retained. The backend stayed 1.3.2; this application update did not alter backend images, schemas, collation or extension versions.

**The estate follows upstream's catalog-client dependency policy; it does not independently pin the SDK to match the backend.**
As of November 9, 2026, on core v0.23.0, Hindsight is catalog plugin 1.2.4 at `f14cc1eb5624b0374cb4d82768eb2e0b9c21ae24`, installed and selected for default/emh/hal.
Its own authored project dependencies are admitted into PM; an installed plugin directory alone does not prove admission or a live provider.
The 1.2.4 project widens `hindsight-client` and `hindsight-embed` to `>=0.10.1,<2`; both resolved packages remain 0.10.3.
Each exact candidate passed the native safe scan before its individual native update and accepted dependency prompt.
Since plugin 1.2.3, the implicit `observation_scopes` default is `shared` rather than `combined`, allowing consolidation across sessions within each bank while preserving lineage tags on facts; the estate accepts this fix without pinning the old default.
Client and server still move independently. The backend remains floating under keel and its existing backup/canary policy is unchanged.

Update core, bundled dashboard, external stable WebUI and plugins together using [the Hermes runbook](hermes-vm.md#application-updates).
After restart, authenticate to the **actual** dashboard Memory and Plugins hub panels: require ready/available/configured and enabled for each of the three profiles, then read existing expected-bank memory without printing content.
Record an empty bank as empty; do not retain a probe to populate it.
A successful helper in a fresh interpreter does not establish that the running dashboard loaded the client.
The October 15 maintenance cleared the demonstrated installed/inactive condition by replacing the old serving processes with PM 3.14; no backend reinstall or migration was performed.
URL, bank selectors/templates, additional banks and `op://` references matched the stopped-state archive; existing-memory reads passed and the earlier write/read round-trip was retained as evidence.
Do not repeat diagnostic writes or add backend Jobs just to reconfirm an existing scheduled canary.

If upstream changes the SDK floor, wire routes or authentication, check the concrete compatibility change before upgrading. Do not override client dependencies merely to equal the server's version.
No estate updater independently changes the SDK.

## Restoring

```sh
kubectl -n hindsight scale deploy/hindsight --replicas=0
```

Take a fresh belt-and-braces dump first if the database is still up — `make hindsight-upgrade` is exactly that, and it costs a minute.
Then pick the artifact:

```sh
kubectl -n hindsight exec deploy/hindsight-postgres -- ls -1 /dumps
```

Dumps are named `hindsight-<UTC timestamp to seconds>.sql.gz`, so the newest name is the newest dump and lexical order is chronological order.
The seven newest **artifacts** are kept, not the seven newest days: a day with three runs consumes three slots, which is correct, because each is a distinct restore point.

If the dump is no longer on the PVC, `restic restore` it from B2 first — the gate's path for it is `/data/pvc-*_hindsight_hindsight-dumps/hindsight-*.sql.gz`.

```sh
gzip -dc hindsight-<timestamp>.sql.gz \
  | kubectl exec -i -n hindsight deploy/hindsight-postgres \
      -- psql -U hindsight -d hindsight -v ON_ERROR_STOP=1
```

The dump was taken with `--clean --if-exists`, so it drops and recreates its own objects and needs no separate drop step.
`ON_ERROR_STOP=1` is not optional: without it a mid-restore error scrolls past and leaves a silently partial database that looks restored.

```sh
kubectl -n hindsight scale deploy/hindsight --replicas=1
```

Migrations reconcile on startup.
Then verify, in this order:

1. `kubectl -n hindsight get pods` — both containers Ready.
2. The `hindsight-canary` monitor goes UP on the next run (or force one: `kubectl -n hindsight create job --from=cronjob/hindsight-canary now-$(date -u +%s)`; a pod log with no `kuma: push not delivered` line already proves the heartbeat landed).
3. `hermes memory status` on VM 103.
4. Spot-check a recall in the control plane at `hindsight-ui.cynexia.net`.

### The restore drill

**Nothing in the nightly checks proves a dump restores.**
The restic gate proves it exists, is fresh, is above a size floor and contains at least one `CREATE TABLE` — all shape assertions.
The only thing that proves restorability is restoring, so do it on purpose, roughly quarterly, into a scratch database rather than the live one:

```sh
kubectl -n hindsight exec deploy/hindsight-postgres -- \
  psql -U hindsight -d postgres -c 'CREATE DATABASE restore_drill'
kubectl -n hindsight exec deploy/hindsight-postgres -- \
  sh -c 'gzip -dc /dumps/$(ls -1 /dumps | grep "^hindsight-" | tail -n 1)' \
  | kubectl exec -i -n hindsight deploy/hindsight-postgres -- \
      psql -U hindsight -d restore_drill -v ON_ERROR_STOP=1
kubectl -n hindsight exec deploy/hindsight-postgres -- \
  psql -U hindsight -d restore_drill -tAc \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
kubectl -n hindsight exec deploy/hindsight-postgres -- \
  psql -U hindsight -d postgres -c 'DROP DATABASE restore_drill'
```

A table count in double figures is the pass.
Zero, or a `psql` that stopped on an error, means the artifact the gate has been calling healthy is not a recovery point.
Record the date of each drill in the pull request that notes it, so "when was this last checked" has an answer.

## Rotating the tenant API key

The tenant key is one value with four consumers: the API validates against it, the control-plane container presents it to the API, the canary authenticates with it, and the Hermes profiles on VM 103 send it on every request.

**It is deliberately stored twice. The duplication is the vault-visibility split, not an accident.**

| Vault item | Read by | How |
|---|---|---|
| `op://Homelab/hindsight/tenant-api-key` | The cluster apply, from the operator's laptop | `${HINDSIGHT_TENANT_API_KEY}` in `homelab/secrets/hindsight.yaml`, resolved by `op run` at apply time |
| `op://hermes/hindsight/tenant-api-key` | Profile-scoped contexts in the shared gateway on VM 103 | hermes's own 1Password secrets provider, resolved through each profile’s own secret scope |

The VM's 1Password service account can see the `hermes` vault and nothing else, so it cannot read the `Homelab` copy; the operator's laptop credential reads either.
Both copies and the live cluster Secret held the same value when they were last compared, on August 27, 2026.
**Nothing keeps them in step.**
No guard, job or apply compares them, so a rotation that updates one item and misses the other splits the key silently — which is why step 4 below checks the outcome rather than trusting the edit.

Rotating means:

1. Generate a new value and update **both** vault items in the table above.
   Updating one splits the key, and the side that was missed stops authenticating at its next restart.
2. `make apply-homelab`, then `kubectl -n hindsight rollout restart deploy/hindsight` — a Secret change does not restart a Pod on its own.
3. **Restart the shared gateway on VM 103** — `hermes-gateway`; restart dashboard and WebUI when their provider state also needs refreshing.
   The provider resolves the reference once, at process start, so a running gateway keeps presenting the old key indefinitely.
   The key is in no file on the VM, so there is nothing to edit.
4. **Confirm the outcome, not the inputs.**
   After the restart, take one chat turn and read the gateway's journal for a Hindsight write — a `401` there means the VM copy did not get the new value:

   ```sh
   journalctl --user -u hermes-gateway --since '10 min ago' | grep -i hindsight
   ```

   A write that lands is proof the whole path agrees, which comparing the two vault items would not give you.
   If you want the inputs anyway, compare **truncated digests** and never the raw values — `op read '<reference>' | tr -d '\n' | shasum -a 256 | cut -c1-12` on each side, the `tr -d '\n'` because `op read` appends a newline and the cluster Secret's YAML scalar does not.
5. **Re-run the smoke test.**
   Tell a profile a fact, start a new session, ask for it back.

Step 5 is not optional and is the whole reason this section exists.
Hermes fails open: with a stale key it keeps working, injects no memories, and drops every retain with a log warning nobody reads.
The canary catches a server that stopped accepting the new key within about 90 minutes — but the canary uses the key from the cluster Secret, so it cannot see a VM still sending the old one.
Only the smoke test can.

The same applies to the control-plane access key, minus the VM: rotate `op://Homelab/hindsight/cp-access-key`, apply, restart, log in again.

## Wiring a Hermes profile

Established against the live install on 2026-08-24, and corrected the same day when the first attempt proved wrong.

**Read [Hermes VM configuration layout and secrets](homelab.md#hermes-vm-configuration-layout-and-secrets) first.**
That section is the single copy of the contract every Hermes plugin and profile on VM 103 obeys: config resolves per `HERMES_HOME` and so per profile, the whole file wins with no merging, the file value beats the environment, secrets go through hermes's 1Password integration and must name the `hermes` vault, the dashboard GUI is not the writer of record, `hermes tools disable memory` strips a provider's tools, and a tool listing is not evidence that a plugin's tools are absent.
Everything below is what hindsight adds to it.

### Where the hindsight plugin config lives

The plugin loads the first of these three that exists:

| Order | Source | Notes |
|---|---|---|
| 1 | `$HERMES_HOME/hindsight/config.json` | The profile's own file. For `emh`, `~/.hermes/profiles/emh/hindsight/config.json` |
| 2 | `~/.hindsight/config.json` | Legacy shared path. Note the leading dot: this is **not** `~/.hermes/hindsight/` |
| 3 | Environment variables | Defaults only, reached when neither file exists |

Two keys additionally accept an environment variable as a **per-key fallback**: `api_key` from `HINDSIGHT_API_KEY`, and `api_url` from `HINDSIGHT_API_URL`.
The fallback applies only when the key is absent from the file, because the file value wins over the environment.
Upstream documentation claims the reverse; the code reads the file first.
Trap 3 depends on this detail.

`bank_id_template` is unchanged by any of the above: `{profile}` expands to the profile name at run time, so `emh` lands in `hermes-emh`.
Every profile can carry a byte-identical config file, which is the point — the file is per profile, but no value inside it differs.

Set the tenant key as a profile-scoped secret:

```sh
hermes -p emh secrets onepassword set HINDSIGHT_API_KEY "op://hermes/hindsight/tenant-api-key"
```

The `hermes` vault is the only one the VM's service account can see, and [Rotating the tenant API key](#rotating-the-tenant-api-key) covers the two-copy design that constraint forces.
**The reference resolves once, at process start**, which is why adding or changing one does nothing until that gateway is restarted.

The per-profile config:

```json
// ~/.hermes/profiles/emh/hindsight/config.json — one per profile, identical contents
{
  "mode": "local_external",
  "api_url": "https://hindsight.cynexia.net",
  "bank_id_template": "hermes-{profile}",
  "recall_budget": "mid",
  "timeout": 30
}
```

Note the absent `api_key`: it belongs in the 1Password-backed environment variable, and trap 3 explains why leaving it out is mandatory rather than tidy.

The 30-second timeout is deliberate, against the 120-second cloud default: the server is on the LAN, so a longer value would only delay noticing that it is gone.

**The extraction key never lands on VM 103.**
In `local_external` mode the plugin makes plain HTTP calls and the `llm_*` client settings are dead; extraction happens server-side, from the key in the cluster Secret.

To activate the provider, run `hermes config set memory.provider hindsight`, then check with `hermes -p emh memory status` (expect `Provider: hindsight`, plugin installed, status available).
Treat that status as weak evidence: upstream issue #80388 records `memory status` reporting available while the runtime path fails, because the two use different predicates.
The canary and trap 2's call test are the real proof.

### Trap 1: never run `hermes tools disable memory`

The hindsight integration guide instructs you to run it.
Do not.
The `memory` toolset gates every memory provider's tools alongside the built-in one, so running the command strips `hindsight_retain`, `hindsight_recall` and `hindsight_reflect` from the agent.

Confirmed live on 2026-08-24: before `hermes -p emh tools enable memory --platform cli` the three tools were absent; after it, `hindsight_recall` executed and returned a memory retained in an earlier session.
This is upstream hermes-agent issues #30979 and #46108, both unfixed — the candidate fix, PR #30991, is open and unmerged.

Suppress the built-in memory tool through the profile's `config.yaml` as the shared contract describes, then confirm the toolset is enabled on every platform you use:

```sh
hermes -p emh tools enable memory --platform cli
hermes -p emh tools --summary
```

### Trap 2: `/tools` cannot prove the tools are missing

Provider tools are appended to the agent at session start and never appear in `/tools` or `hermes tools list`, whether or not they work.
PR #30991 would add that visibility and is unmerged.

Verify by use, not by listing:

```sh
hermes -p emh chat -q "Call the hindsight_recall tool with the query 'test' and show me the raw result."
```

A returned result proves registration.
A reply that no such tool exists is the only meaningful negative.

### Trap 3: the dashboard GUI writes secrets to disk in cleartext

The field the dashboard **fails to save** is the API server URL: it reports saved and silently is not (observed 2026-08-24).
Set `api_url` by editing the file, then restart the gateway (`systemctl --user restart hermes-gateway`).

What it **saves too much** of is the API key: the literal value lands in the profile's `hindsight/config.json` as cleartext, which defeats the 1Password integration and puts a live credential into the nightly backup zip.
Delete `api_key` from the file and let `HINDSIGHT_API_KEY` supply it.
Deleting is required, not cosmetic — the file value wins over the environment, so a stored key shadows the 1Password-backed variable for as long as it remains.

Re-check after any GUI session, on every profile:

```sh
grep -c api_key ~/.hermes/profiles/emh/hindsight/config.json   # expect 0
```

A non-zero count means a cleartext credential is on disk: remove it, restart the gateway, and rotate the key if the file has been backed up since.

### Adding a second profile

Adding a profile takes four steps, because the config file is per profile:

1. Copy the config file to `~/.hermes/profiles/<name>/hindsight/config.json`.
   The contents are identical every time — `bank_id_template` resolves `hermes-<name>` at run time, and banks auto-create on first write.
2. Set the profile-scoped secret, from the `hermes` vault: `hermes -p <name> secrets onepassword set HINDSIGHT_API_KEY "op://hermes/hindsight/tenant-api-key"`
3. Enable the provider for that profile, then confirm it with trap 2's call test.
4. **Configure the new bank's missions — do not skip this.**
   A fresh bank inherits memory defense from the server's default bank template, but its three missions (`retain_mission`, `reflect_mission`, `observations_mission`) and dispositions start empty, and upstream's guidance calls misconfigured missions the single biggest cause of low-quality memories.
   Set them in the control plane UI once the bank exists, using `hermes-emh`'s as the pattern: name the fact types to extract AND what to ignore; keep trend conclusions but never raw readings (measurements are queryable live at the health-data MCP server); give reflect the agent's persona plus an accuracy-over-inference rule; give observations the durable-versus-transient distinction and contradiction flagging.
   Tailor the domain content to the new agent's role — EMH's health focus does not transfer to an ops agent.

Before onboarding a profile, run the two-bank isolation test once — retain into `probe-a`, recall from `probe-b`, expect nothing — then delete both probe banks from the control plane.

## Monitoring

Two uptime-kuma **push** monitors, both driven from an EXIT trap — `up` on exit 0, `down` otherwise: `hindsight-pg-dump` (86400s interval, one retry at 7200s) and `hindsight-canary` (3600s interval, one retry at 1800s).
They replaced two healthchecks.io checks of the same names on August 26, 2026; tokens are in the `hindsight` 1Password item.
There is no start signal — the push API has none — so `activeDeadlineSeconds` is the whole of the hang bound and the monitor's interval plus retry is the silence bound.
Query the live roster through [uptime-kuma.md](uptime-kuma.md#monitor-list).
The reasoning behind the canary is in [monitoring.md](monitoring.md#healthchecksio-checks).

**`/health/live` has no consumer outside the cluster.**
It used to: the deleted update wrapper on VM 103 read its `version` field to choose a `hindsight-client` to install.
That went with the wrapper, and the client is no longer pinned from here at all — see [The client on the hermes VM](#the-client-on-the-hermes-vm).
The remaining callers are the Deployment's own liveness probe and the canary, both in-cluster, which is why the endpoint is unauthenticated.
The liveness probe requires API version 0.9.1 or later; the VM does not require an equal client version.

An uptime-kuma **HTTP** monitor could not do the canary's job: kuma runs on the VPS, which has no route to any `*.cynexia.net` address.
A **push** monitor reverses the direction — the canary pod calls outward to `uptime.cynexia.com` through the Access bypass — which is why the reporting side could move to kuma while the probing side could not.

Read `verdict=` in a canary failure heartbeat first:

| `verdict=` | What broke |
|---|---|
| `retain-failed` | The API rejected the write. A rotated or mistyped tenant key, a dead API, an unreachable database, or a contract change after a bump |
| `recall-failed` | The write landed but the search call errored |
| `recall-miss` | Both calls succeeded and the search returned nothing. The retrieval side — embeddings, the reranker, or an emptied bank |

And in a dump failure heartbeat:

| `verdict=` | What broke |
|---|---|
| `dump-failed` | `pg_dump` itself. Usually the database being down or the password being wrong |
| `empty-dump` | The dump ran and produced nothing worth keeping — no `CREATE TABLE`, or below the size floor. It was **not** published, deliberately |

Silence on either monitor is a failure too, and that is the point of the dead-man's-switch: a cluster that is down runs no CronJob, so it pushes nothing at all and the monitor goes DOWN at its interval plus retry.
The full detail behind each verdict — the table counts, the byte sizes, the two HTTP statuses — is on the pod log's `detail:` line; the one-line heartbeat carries the verdict and one or two numbers.

**One profile once wrote nothing for four days, and no check here noticed.**
From August 23 to August 27, 2026 the `default` profile's memory writes all returned `401 Invalid API key`: its gateway had started the day before `~/.hermes/config.yaml` gained the `HINDSIGHT_API_KEY` reference, so the plugin initialised with an empty key and kept it until the process was restarted — `emh` and `hal`, whose gateways started after the reference landed, were unaffected throughout.

Nothing detected it, and that gap is the part worth keeping: the canary authenticates with the cluster's own copy of the tenant key and passed throughout, a chat turn returns 200 because the write is on a background path the response does not wait for, and `/health` checks database connectivity rather than auth validity.
**A profile that has retained nothing looks identical to a healthy one from every check in this estate.**
A gateway journal search would have caught it; the WebUI update flow adds no estate-specific memory-write verification.
Inspect the affected gateway's journal when client writes fail despite a healthy canary:

```sh
journalctl --user -u hermes-gateway --since '10 min ago' | grep -i hindsight
```

If a 401 appears again, restart that profile's gateway first — a reference the running process never read is the cheapest explanation.
If it survives the restart, work the key the profile presents against the key the server accepts: [Rotating the tenant API key](#rotating-the-tenant-api-key), then [Trap 3](#trap-3-the-dashboard-gui-writes-secrets-to-disk-in-cleartext), because a key the GUI wrote into `config.json` shadows the 1Password-backed variable until it is removed.

**What none of this catches:** whether the extraction model is producing *good* memories.
The canary proves writes are accepted, not that they were understood.
If memories start coming back subtly wrong, no automated check here will say so.

## Removing it

Nothing else in the estate references hindsight, which was a design goal.

1. Point Hermes back: `hermes config set memory.provider <previous>`, and restore the built-in memory tool by removing the `memory.memory_enabled` and `memory.user_profile_enabled` false flags from each profile's `config.yaml`.
2. Optionally export the banks from the control plane, if the memories are worth keeping in a portable format.
3. Take a final dump and let that night's restic run capture it.
4. Remove the following configuration in one commit.
   Delete `- hindsight` from `homelab/kustomization.yaml` and delete the `homelab/hindsight/` tree.
   Delete `homelab/secrets/hindsight.yaml` and its entry in `homelab/secrets/kustomization.yaml`.
   Remove the namespace block from `homelab/bootstrap/namespaces.yaml`.
   Remove both Hindsight `REQUIRED_TARGETS` entries from `scripts/check-ping-bodies.py`.
   Find every `HINDSIGHT_*` variable in `.env.tpl` and both Makefile lists.
   Remove those variables, the `hindsight-upgrade` target, and its help line.
   Remove any remaining Hindsight-specific Renovate rules.
   Remove the Hindsight backup gate entries and its rows in `monitoring.md` and `uptime-kuma.md`.
5. `make apply-homelab`, then `kubectl delete namespace hindsight`.
6. Delete both uptime-kuma push monitors and both Route53 records.
7. `local-path` uses `reclaimPolicy: Retain`, so the PV directories survive on the node.
   Delete them by hand once the final restic snapshot is confirmed.
8. Keep **both** 1Password items — `op://Homelab/hindsight` and the VM's `op://hermes/hindsight` — until the dumps have aged out of restic retention, then delete them.

Leave the `df` disk-usage check in the restic gate.
It was added alongside hindsight but it is not about hindsight: it watches the node SSD every workload shares.
