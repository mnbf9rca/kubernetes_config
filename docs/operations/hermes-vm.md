# The Hermes VM

VM 103 (`hermes.cynexia.net`) runs the Hermes agent.
Its multiplexed gateway serves messaging profiles and the Webapp.
A separate process serves the bundled dashboard.
It is not a Kubernetes cluster, so none of this repository's cluster machinery reaches it.
The operator maintains VM configuration, sandbox policy and host health checks under `hermes-vm/`.

This page covers that machinery — how to read it, how to install it — and the VM facts that keep being rediscovered.
Update core, its bundled dashboard, gateway Webapp and plugins together using [Application updates](#application-updates).
There is no update timer or update-estate step.

Profiles own their live instructions, scripts, skills, plugins, jobs and state.
The default home is `~/.hermes/`. For a named profile use `~/.hermes/profiles/<profile>/`.
The operator maintains host infrastructure in git. Agent-owned files in the same tree are dated snapshots.
For example, the [Hal reply script](../../hermes-vm/scripts/hal-reply-actions.py) records the 2026-10-24 revision.
Read [the ownership rules](agent-teams.md#documentation-rules) before recovery. Never reinstall a profile from these examples over newer work.

**Separate host maintenance from profile work.**
Check `systemctl --user list-timers --all` as hermes and `~/.local/bin/hermes -p <profile> cron list` before maintenance.
Preserve the pre-window state of agent-owned timers and jobs.
The [maintenance schedule](#the-schedule) separates security reboots from liveness checks and idle sandbox replacement.
The [morning check](hal-daily-check.md) and [security review](#security-reviewer-operation) have separate contracts.

**Nothing mechanical guards runbook prose**, which is why its disclosure rules are written into the steps they govern rather than referenced.

## Application updates

“Update Hermes” includes **core, the bundled dashboard, gateway Webapp and plugins**.
Use the upstream `hermes update` route for core; keep its official-install **implicit stable** default.
An official install ahead of stable waits for a later release instead of rolling back.
Do not set an explicit stable channel or advance core with `git pull`.
Bundled plugins move with core; update every non-bundled plugin through `hermes plugins update`, accepting only a safe scan verdict and verifying every affected profile.
Complete the maintenance and the runtime verification below together.
There is no scheduled application updater.

Read every intervening stable core release note before opening the window.
Compare changed defaults, migrations, dependencies and deprecated options with this VM's saved and effective configuration.
Escalate configuration, credential, mount or profile-behaviour changes before applying them.
[Core v0.22.3](https://github.com/NousResearch/hermes-agent/releases/tag/v0.22.3) changed `sessions.auto_prune` from true to false by default, so a missing key changes effective behaviour.
The October 30 maintenance explicitly retained `sessions.auto_prune: true` with 90-day retention on every existing profile.

1. Prepare the window.
   1. Record the core commit, install stamp and each installed plugin’s version and source pin per profile.
   2. Record PM state, pending state and unit enablement.
   3. Set `HERMES_DISABLE_LAZY_INSTALLS=1` for preparatory Hermes commands.
   An ordinary worker command can complete a pending update without the operator.
2. Hold unattended reboot.
   1. Install a temporary final-sorting apt drop-in containing `Unattended-Upgrade::Automatic-Reboot "false";`.
   2. Verify the effective setting with `apt-config dump`.
   3. Retain the hold through verification and any controlled reboot.
3. Quiesce writers.
   1. Stop and disable the shared gateway and dashboard.
   2. Stop the discovered observer timers without changing enablement.
   3. Require their observer services to be inactive.
   4. Inspect user/system `hermes-worker-*` scopes with root visibility.
   5. Stop an orphan only after proving it has no Hermes/Python work or open store handles.
   6. Check sandbox background tasks separately.
4. Create recovery.
   1. Stream the stopped-state archive to a private off-host 0700 directory.
   2. Include `~/.hermes`, units/drop-ins, launchers, interpreter targets, `/etc/hermes` and every unit EnvironmentFile.
   3. Require archive mode 0600.
   4. Verify gzip, tar and copied SQLite stores.
   5. Remove the disposable plaintext extraction.
   6. Retain the credential-bearing archive until the operator explicitly deletes it.
5. Prepare the next source advance.
   1. Compare each local skill with its own pre-window copy. Preserve [profile-specific differences](safer-web-reader.md#shared-and-hal-skill-revisions).
   2. Establish its ownership and recoverable home.
   3. Move untracked dashboard build remnants to private recovery storage before advancing the checkout.
   Preserve untracked paths until verification is complete. Never use `git clean` here.
6. Update the application.
   1. Review core's proposed source target.
   2. Update core through its upstream updater.
   3. Preserve profile `op://` references, mail pins, client selections and bank identities.
   Do not reinstall the Hindsight backend.
   4. After updating core, run `hermes plugins list --plain` for default and each named profile.
   Bundled plugins move with core; inspect every non-bundled plugin's installed and offered version/source pin.
   Read its upstream changes against the affected profiles' configuration before proceeding; escalate configuration, credentials, mounts or profile-behaviour changes first.
   5. Update every non-bundled plugin through `hermes plugins update <name>` in each home where it is separately installed, using `-p <profile>` for named profiles.
   Accept only the native scanner's **safe** verdict; stop and escalate **caution** or **dangerous**, without `--force`, confirmation or a scan bypass.
   Catalogue updates can silently accept caution on reviewed pins: first stage the exact offered pin with the updater's user-file carry rules and run `hermes_cli.plugins_install_scan.scan_plugin(plugin_dir, source="", reviewed=())` in the selected PM runtime (`tools.plugin_guard` is its forwarding shim), requiring safe before invoking the updater.
   Record the scan verdict and resulting version/pin for every copy; do not treat the updater's exit status alone as scan evidence.
   6. Follow upstream's plugin activation/restart guidance, then verify every affected profile and the feature each plugin serves after the coherent runtime starts.
   For Hindsight this means the actual dashboard panels/hubs, existing expected-bank reads and scheduled backend canary in step 11.
7. Gate completion.
   1. Require a matching built install stamp without `adoptedAt`.
   2. Require the upstream `completion_pending_path` to be absent.
   3. Require safe selected SQLite and a current PM environment.
   4. Run `hermes pm status` and `hermes pm doctor` under the guard.
   5. Distinguish actual update receipts from PM-sync receipts.
   6. Check kernel-lock ownership and upstream's owed-restart predicates.
   Leave marker files to upstream.
   A failed historical receipt alone is not a reason to run completion again.
8. Persist terminal policy.
   1. Run the setup helper with `--policy-only` for default and every profile directory.
   2. Require its actual `build_profile_terminal_scope` assertions to pass.
   3. Preserve profile mounts and secret references.
   Confirm the profile image and Docker restore fallback survive bulk configuration saves.
9. Start the coherent runtime.
   1. Let upstream maintain the PM-aware gateway launcher and multiplex topology.
   2. Restart the shared gateway if the updater did not already do so.
   3. Restart the dashboard explicitly.
10. Check the agent runtime.
    Run `/usr/bin/python3 /home/hermes/.hermes/scripts/hermes-agent-runtime.py` from `/`.
    It imports `run_agent` through the current PM launcher with lazy installs disabled.
11. Verify profiles.
    1. Authenticate to the actual dashboard using `op://hermes/hermes-dashboard/password` inside the verification process.
    2. Check the Memory panel on each profile intended to use Hindsight.
    3. Require enabled runtime status at `/api/dashboard/plugins/hub` for each profile.
    4. Read existing expected-bank memory without printing content.
    5. Check the existing scheduled backend canary.
    6. Exercise used HA calls read-only.
    7. Preserve the operator’s HA access boundaries and each profile’s pre-window settings.
    Never print passwords, cookies or memory text.
    Do not repeat diagnostic memory writes or create backend Jobs.
12. Verify serving topology.
    1. Require both hermes-gateway and hermes-dashboard enabled and active.
    2. Check each expected messaging profile connected exactly once in the profile connection logs.
    3. Require safer_web_reader and security_reviewer to remain worker-only.
    4. Require HTTP 200 without redirects from `http://127.0.0.1:9120/api/health`.
    5. Exercise an authenticated emh Webapp chat using the read-only health-data help tool.
    6. Run authenticated dashboard MCP tests for Health-data and HA-MCP.
    7. Require the health-data help tool and a read-only HA system information call through the tools advertised by the current server.
    8. Restore observer timers to their previous active/enabled states.
    9. After startup finishes, check `/home/hermes/.hermes/logs/errors.log` and each `/home/hermes/.hermes/profiles/<profile>/logs/errors.log` for new `Failed to load plugin` entries since the restart.
    Resolve any plugin-load failure before accepting the update.
    Successful live tool execution and dashboard discovery are the completion evidence; registration lines can support them.
    Do not change configuration or core to manufacture a registration line.
    The shared runtime record omits secondary mailbox connections.
    Existing observer failures remain outside this procedure.
13. Verify sandbox and jobs.
    1. Pull desktop and the configured reviewer image.
    2. Refresh only stale containers proven idle by platform and Docker process checks.
    3. Prove a new terminal sees its existing durable home/workspace.
    4. Preserve cron IDs, schedules, model pins and delivery.
    5. Require the alive job to be enabled and no_agent.
    6. Find the live liveness job ID in `hermes cron list` and pass it to `cron.jobs.trigger_job` in the selected runtime.
    7. Require its gateway-owned run and uptime-kuma's `verdict=ok units=2/2 webapp_http=200`.
    Test an upload through the Webapp and read it in a sandbox.
    CLI `cron run` can use a different secret environment.
14. Close the window.
    1. Verify the [reader tool surface](safer-web-reader.md#verification-procedure) with a dispatched public diagnostic.
    2. Check stores with selected store SQLite.
    3. Check reboot-required while the hold remains installed.
    4. Perform an owed reboot under supervision.
    5. Recheck services, panels and chat after any reboot.
    6. Remove the temporary apt hold as the **last VM mutation**.
    7. Require Automatic-Reboot true, WithUsers true and time 04:45.
    Keep the hold if a required gate fails.
    Do not patch core or weaken the broker.

### Retirement record · 15 December 2026

The gateway Webapp replaced the external WebUI. Its old conversations were not migrated.
The old hostname, Access app, dedicated phone credential, service and shared upload directory were retired together.
Keep the dashboard’s separate Uptime policy when editing Access.

### Lessons from application updates

- Check the effective context window and compaction threshold after an update. Without live or cached account limits, a model missing from the offline allowlist can silently receive a much smaller window than its saved name suggests.
- For the house mailbox, start the subject with `House:` followed by a space. Mail without that prefix can be silently ignored. Check the receiving filter before diagnosing transport failure.
- The operator declined `google`, `hermes-mobile-app-connector`, `qqbot` and `weixin` during the Hermes 1.0 update. A later catalog offer alone gives no permission to install them.

- A successful PM setup receipt can coexist with an interrupted application update. Check the source, install stamp, selected runtime and stored schemas together.
- An older system SQLite can wrongly report FTS5 trigram corruption. Check the stopped copy using the selected store runtime.
- Restart the serving processes before assessing Memory or plugin availability. A successful CLI probe alone does not establish gateway readiness.
- When enabling Webapp for the first time, build missing browser assets with `hermes webapp --build-only`. Check protected routes with and without authentication.
- Check the receiving MTA’s topmost Authentication-Results on a permitted message before trusting a mailbox pin. A successful connection is insufficient.
- If a reviewer task reports `nous_auth_missing_access_token`, verify the intended provider first. For an approved Nous login the operator can run the following from a private terminal and then repeat the task.

```bash
ssh -t hermes@hermes.cynexia.net '/home/hermes/.local/bin/hermes -p security_reviewer auth add nous --type oauth'
```

Keep private recovery archives and their integrity records together under operator control. They contain credentials. Deletion requires explicit authorization.

### Reader managed-worker defect and local repair: issue 146

A managed worker once lost its profile deny-list and exposed Kanban tools during a public diagnostic.
The operator reversed the core patch. Do not reapply it.
Use the reader-only override grant and [dispatched worker checks](safer-web-reader.md#verification-procedure).
[Issue 146](https://github.com/mnbf9rca/kubernetes_config/issues/146) records the defect.
After an update or restore, verify the dispatched surface before relying on this plugin workaround.

### Dashboard Migrate config

The [System action](https://github.com/NousResearch/hermes-agent/blob/v0.23.0/hermes_cli/web_routers/status.py#L862) spawns `hermes config migrate` for the selected profile.
Check the selected profile’s schema before migrating. The action can also inspect environment formatting and MCP entries.
Preserve stale restart markers and incompatible plugin manifests privately before moving them out of discovery. Check unit logs and the live plugin list after restart.

## Rollback

On the operator’s Mac, locate private recovery directories with `find "$HOME/.codex" "$HOME/Downloads" -maxdepth 1 -type d -name 'hermes-recovery-*' -print`.
Check the archive against its private integrity record before extracting. Keep checksums beside the archives and retain these credential-bearing files until the operator authorizes deletion.
An archive taken mid-update can combine completed source with older stores. The October 15 `pre-completion.tar.gz` is one such recovery point. Check migration state and unit compatibility before starting any restored services.

Restore a matching stopped-state archive: source, PM generations/interpreter targets, launchers, configs, clients, units/drop-ins, stores and WALs together.
Stop all serving units, observer timers/services, worker scopes and sandbox writers first; retain the reboot hold.
Create private failed-state parents outside every archived tree and outside the archive location, on the destination filesystems.
Move each non-overlapping archived top-level destination into them; require the original destinations absent before extraction.
**Never overlay a newer tree**: leftover PM state, migration manifests, drop-ins or WALs can make the restored combination incoherent.
Restore original ownership/modes; run user daemon-reload. Keep failed-state trees intact and services disabled until the recovery start is chosen.
Keep the live false reboot hold unchanged: exclude its archived reference leaf from extraction and never move the whole apt configuration directory.
Forward-only schema changes and pruning require the matching stores, and restoring loses writes since the recovery point.
Do not erase ledgers, restore only Git, shrink disks, or roll back remote Hindsight banks.

## Topology: what runs where

Each profile owns its persona, secrets, mailboxes, memories and sessions. Check the shared gateway for admitted profiles.
Check the gateway’s profile connections and `hermes profile list` for admission. Keep quarantined reader and security review roles worker-only.

### The processes

| Unit | Role | Port |
|---|---|---|
| `hermes-gateway` | Multiplexed messaging, cron, dispatcher and profile owners |8642 API|
| `hermes-gateway` Webapp listener | Browser-hosted Desktop |9120|
| `hermes-dashboard` | Profile administration and Memory/Plugins panels |9119|

The homelab tunnel publishes the dashboard at `hermes.cynexia.com` and Webapp at `hermes-web.cynexia.com` behind Cloudflare Access.
Treat LAN listeners as reachable independently of Cloudflare. Inspect `ss -ltn` and the host firewall before relying on isolation.
When publishing Webapp set `webapp.public_url` to `https://hermes-web.cynexia.com` and bind the listener for the tunnel.
Its public URL declares the trusted browser host/origin and sign-in callback; the non-loopback listener requires its own sign-in.
Check the Webapp policy and session length under Cloudflare Zero Trust → Access → Applications. Restrict browser access to the approved identity policy.
The dashboard retains the shared email policy and its Uptime service policy.
Each proxied CNAME targets the homelab tunnel. Homepage lists both services.
The published Access gate is separate from each application's authentication.
Lingering keeps the two user units running under the upstream PM runtime.
Discover observer timers and their corresponding services with `systemctl --user list-timers --all`. Agent-owned timers are outside the host reinstall procedure.

### The state tree

```
~/.hermes/                       the DEFAULT profile's home, and the shared root
  hermes-agent/                  the shared checkout; PM selects dependency environments
  config.yaml  .env  auth.json   default profile: settings, environment, provider tokens
  shared/nous_auth.json          provider tokens, shared by every profile on purpose
  scripts/                       cron scripts and the guarded deep-import helper
  attachments/                   files attached to the default profile’s sessions
  sandboxes/docker/<task-id>/home   each sandbox's writable /root
  workspace/                     the default profile's sandbox /workspace
  profiles/
    <profile>/         named home, settings, workspace and private records
```

### The three roles

The **gateway** is the shared always-on owner for the profiles: it holds the connections that arrive unprompted.
It runs the platform adapters (a Telegram bot connection, an email adapter polling IMAP), it runs that profile's cron jobs, and it starts that profile's MCP servers as child processes.
The shared gateway runs the default profile’s daily alive check and the weekly sandbox refresh ([step 5](#5-create-the-daily-checks-cron-job), [step 6](#6-install-the-sandbox-refresh-job)).

The **dashboard** is an administration panel for the default profile: configuration, credentials, sessions, logs and cron.
It is reached at `https://hermes.cynexia.com`, and it starts a mail MCP server of its own.

For secondary email profiles such as `hal` and `emh`, the dashboard can keep `fatal` after the receiver reconnects.
The email adapter records the failure but does not publish `connected` after recovery, so this flag shows the last error rather than the current receiver state.
A later `IMAP reconnect test passed` line in `/home/hermes/.hermes/profiles/<profile>/logs/gateway.log` confirms mailbox reconnection; the subsequent `email reconnected` line confirms the platform has reconnected.
The known recurring IMAP `UNEXPECTED_MESSAGE` error usually recovers in about a second and needs no action.

The **Webapp** is the gateway’s browser interface. Restarting the gateway refreshes this listener too.
Check authenticated profile replies separately from HTTP health.

### emh fitness and nutrition skill

For an approved emh rebuild, the optional upstream [fitness-nutrition skill](https://hermes-agent.nousresearch.com/docs/user-guide/skills/optional/health/health-fitness-nutrition) provides calculators and lookup examples. A lookup does not log a meal.

Install it for emh only:

```sh
/home/hermes/.local/bin/hermes -p emh skills install official/health/fitness-nutrition --yes
```

Check the installed skill and dependencies in the emh home. For authenticated USDA access, add this reference to the existing `secrets.onepassword.env` map:

```yaml
secrets:
  onepassword:
    env:
      USDA_API_KEY: op://hermes/usda-fooddata/api-key
```

The key is resolved on the host and is not stored literally in profile YAML or this repository.
The upstream skill declares optional `USDA_API_KEY` in `required_environment_variables`.
Loading it through `skill_view` registers that one name for profile-scoped terminal passthrough.
No `docker_env`, `docker_forward_env`, managed-scope change or egress proxy is needed.
The skill uses `DEMO_KEY` when the variable is absent; a missing reference leaves successful existing 1Password lookups intact.
A live gateway keeps its secret-source snapshot.
After changing the map or rotating the key, run `systemctl --user restart hermes-gateway` on the VM to refresh the shared gateway owner; this interrupts all gateway profiles.
The classic CLI's `/reload` only refreshes that client's `.env`; it does not refresh the gateway's 1Password snapshot.
Never print the key or enable shell tracing around USDA requests.

Verify with synthetic inputs in a fresh authenticated Webapp conversation. Check both calculator and provider access without printing credentials.

[wger 2.5 removed `/api/v2/exercise/search/`](https://github.com/wger-project/wger/releases/tag/2.5); that example returns HTTP 404.
Use `/api/v2/exerciseinfo/` for exercise lookup; the gateway chat verified its JSON list with HTTP 200.
**Pass `M` or `F` to `tdee` and `bodyfat`.**
Any other sex value, including `male`, silently selects the female formula; `bodyfat` can also fail if the hip measurement is missing.

### What is shared and what is per profile

Shared: the checkout and PM tool store, the host, the docker daemon and its sandboxes, and the provider credentials.
Per profile: `config.yaml`, `.env`, `auth.json`, workspace, logs, sessions, memories, skills and cron store.
The rule for reading any path is that a profile is just a different `HERMES_HOME`, which is the contract set out in [homelab.md](homelab.md#hermes-vm-configuration-layout-and-secrets).

Two consequences have already cost time, and both come from sharing.

**Keep secret names unique across the shared gateway.**
Use [per-profile prefixes](#5-secrets-if-the-profile-needs-any) so environment fallback cannot select another mailbox.

**Concurrent refreshes can invalidate a shared grant.**
For `openai-codex`, check the selected provider and the provider names in the profile and root `auth.json` files. Empty local providers can mean fallback to the shared grant. Never dump credentials.
That provider rotates its refresh token on every refresh, so two processes refreshing the same grant leave one of them holding a revoked token (`_write_through_provider_state_to_global_root` in `agent/credential_pool.py` explains it, and its write-back is best effort).
The failure reads `refresh_token_reused` in `~/.hermes/auth.json`, and re-authenticating is the only repair.

## Lingering is a precondition

```sh
loginctl enable-linger hermes
loginctl show-user hermes -p Linger        # must print Linger=yes
```

Without lingering, the `hermes` user manager stops when the last session ends.
Every hermes user unit dies at the next reboot — **and the daily check dies with them**, because it runs as a cron job inside `hermes-gateway` rather than on a timer of its own.

That is the nastiest failure mode here: **the monitor that would report the outage is itself down.**
A stopped scheduler cannot send a failure. Use [Kuma’s live settings](uptime-kuma.md#monitor-list) to determine the silence window.
Moving the check inside the gateway did not create that coupling — a user timer died with lingering too — but it tightened it: one process's death now stops both the thing being watched and the watching.

One thing catches it sooner: the `hermes` HTTP monitor probes the dashboard on `hermes.cynexia.com`, and `hermes-dashboard` is one of the units that died, so that monitor goes red at its own interval.
If the external Hermes API check fails while the scheduler heartbeat is green, check lingering first.

The reboot is automatic and can happen any night at 04:45 UTC, so an un-lingered rebuild is not a latent problem.
It is a problem the first night.

## Reading a DOWN hermes-app-alive

Schedule the daily check an hour after the 04:45 UTC reboot window. Inspect `hermes cron list` in the default home for the effective schedule and last run. Check for a catch-up run after a reboot.
Read the [live interval and retry settings](uptime-kuma.md#monitor-list) before estimating when silence will alert.

| `verdict=` | What it means | First thing to do |
|---|---|---|
| `units-down` | Not every hermes user unit is active. `units=<active>/<expected>` carries both counts, and the expected one is derived from the `UNITS` list in the script, so it follows the list rather than a number written down here | `systemctl --user status` each unit in that list. If none are up, check `loginctl show-user hermes -p Linger` first |
| `import-failed` | The selected PM runtime cannot import `run_agent`. | Read the traceback in the gateway journal. Repeat the guarded runtime check from step 10. |
| `webapp-unreachable` | The gateway listener failed to return HTTP 200. `webapp_http=000` means connection failure. | Check `journalctl --user -u hermes-gateway` and the Webapp listener configuration on port 9120. |
| **No beat at all** | The VM is off, the user manager is not running, lingering was lost, `hermes-gateway` is down, the cron job was deleted from the agent's store, the push token stopped being injected, or the Cloudflare Access bypass on `/api/push/*` was removed | `journalctl --user -u hermes-gateway` carries the run and its stderr — every one of those fails loudly there. Then `hermes cron list`, then the bypass. **A bypass regression turns every push monitor in the estate red at once, which is the tell** |

**The job inherits its token.** The 1Password provider resolves `HERMES_APP_ALIVE_PUSH_TOKEN` from the default profile's `secrets.onepassword.env` at gateway start, the cron subprocess inherits it, and the script assembles the push URL from it in memory.
A missing or empty variable fails the run at its first line — loudly, on stderr, before anything else happens.
**That cannot push a false `down`**: with no token there is nowhere to push at all, so uptime-kuma sees silence and reports it on its own heartbeat.

**A daily line of Python import noise in the journal is normal, not a fault.**
The check deliberately does not discard the interpreter's stderr, because the traceback names which import failed and that is the whole answer to "what broke".
The traceback goes to the journal and never near the pushed message, which carries only `verdict=`, `units=` and `webapp_http=`.

## Installing or reinstalling

A VM rebuild must repeat all of this.
The nightly `hermes backup` zip covers `~/.hermes`, so it carries the profile config — the token injection in step 4 — and the cron store holding both jobs, from steps 5 and 6.
Default scripts live at `~/.hermes/scripts/`; reviewer cleanup lives in its own profile scripts directory. Both scripts and their owning cron stores ride that zip together.
That coupling is the right one, because the store names each script by bare filename, so a restore bringing back one without the other would leave a job pointing at nothing.
The four apt files and `/etc/hermes/config.yaml` sit outside the zip, and they are rebuild territory.
**Restore `/etc/hermes/config.yaml` and verify every profile's YAML/env terminal fallbacks. Missing both the managed policy and usable fallbacks can run terminal tools on the host without an alert.**
**Do not trust the restored cron store without looking**: `hermes cron list` after a rebuild, because a check that quietly failed to come back looks exactly like a healthy day until the heartbeat lapses.

### 1. Lint first

```sh
make check-vm-scripts
```

This VM-script guard runs in no preflight or schedule. The three image workflows cover InfluxDB MCP, Ente export and reviewer-image inputs; none of them runs this guard for installed VM scripts.
Run this guard before installing repository-owned VM scripts.
The files under `hermes-vm/` are not rendered by kustomize, so `make check-script-lint` cannot see them: `make check-vm-scripts` is their guard, and for this VM it is `shellcheck -s sh` over every `*.sh` under `hermes-vm/scripts/`, `scripts/check-ping-bodies.py hermes-vm` and the alive-check test `hermes-vm/scripts/test_hermes_app_alive.py`.
For coverage inspect the paths in `make check-vm-scripts`. Passing checks validate repository files only.
The same target also checks `nut-pi/scripts/`, including the `hc-mail` routing test.
Run it by hand after touching machine scripts, and before copying them to their host.

### 2. Install the daily check's script

Install the shell script and its Python deep-import helper; the other copies are the refresh script in [step 6](#6-install-the-sandbox-refresh-job) and the profile helper in [step 7](#7-pin-the-docker-terminal-backend).

```sh
scp hermes-vm/scripts/hermes-app-alive.sh hermes-vm/scripts/hermes-agent-runtime.py \
  hermes@hermes.cynexia.net:/home/hermes/.hermes/scripts/
ssh hermes@hermes.cynexia.net 'chmod 0755 /home/hermes/.hermes/scripts/hermes-app-alive.sh'
```

**The directory is not a preference.**
`hermes cron create --script` takes a bare filename resolved under `$HERMES_HOME/scripts/` and rejects an absolute path outright, so a copy installed anywhere else can be run by hand but cannot be scheduled at all.
Steps 5 and 6 both depend on this.
**Keep exactly one copy.**
An earlier draft of this page installed to `/home/hermes/bin`; two copies is a parity trap in which the file the scheduler runs and the file an operator edits are different files, and nothing says so.

There is no systemd unit and no environment file.
Lingering still has to be on, because the gateway that runs the check is a user unit:

```sh
loginctl enable-linger hermes
```

### 3. Create the monitor and store its token

For a new daily scheduler push monitor, start with a 24-hour heartbeat and one six-hour retry to allow for maintenance. Store the token as `[text]` at `op://hermes/hermes-app-alive/kuma-push-token`.
The monitor and the vault field are both created by hand; no manifest in this estate assembles the URL.
See [uptime-kuma.md](uptime-kuma.md#push-monitors).

**The vault is `hermes`, and that is what makes step 4 work.**
The VM's 1Password service account can see only that vault, so any reference the VM itself resolves has to live there; a reference the operator's laptop resolves may live anywhere.
The placement was chosen for this on August 26, 2026, before anything on the VM read it.

### 4. Inject the token into the default profile

Add **one** entry to the default profile's `secrets.onepassword.env`:

```yaml
secrets:
  onepassword:
    env:
      HERMES_APP_ALIVE_PUSH_TOKEN: op://hermes/hermes-app-alive/kuma-push-token
```

Edit `~/.hermes/config.yaml` directly, or drive it through the `hermes secrets onepassword` command group — its help line reads `onepassword (op, 1password)`, so all three spellings of the group work, but **check `hermes secrets onepassword --help` for the subcommand that sets an entry**; no session has run one.
Then restart the gateway, because the provider resolves these references at start:

```sh
systemctl --user restart hermes-gateway
```

This is the same mechanism `HINDSIGHT_API_KEY` already uses on all three homes.
`HERMES_APP_ALIVE_PUSH_TOKEN` is declared by the default profile alone, which is what [step 5 of Creating a profile](#5-secrets-if-the-profile-needs-any) requires of every entry in every profile's map.

**The variable name is load-bearing and must not be "tidied".**
The cron subprocess sanitiser in `tools/environments/local.py` (`_sanitize_subprocess_env`) strips by **name**: every provider-registry name, anything matching `AUXILIARY_*` or `GATEWAY_RELAY_*`, and a fixed always-strip list.
`HERMES_APP_ALIVE_PUSH_TOKEN` belongs to no registry, so it passes through to the script.
Renaming it into any of those shapes removes it silently, and the check then fails its first line every day.

### 5. Create the daily check's cron job

The check runs as a **`no_agent`** cron job: the scheduler runs the script on schedule and delivers its stdout directly, skipping the agent entirely, so it costs **zero model tokens**.

```sh
/home/hermes/.local/bin/hermes cron create --name hermes-app-alive \
  --no-agent \
  --script hermes-app-alive.sh \
  --deliver local \
  '45 5 * * *'
```

Check `hermes cron create --help` on the installed release before using this example.
Four details are easy to get wrong, and only the last of them fails quietly:

- **The schedule is positional.**
  There is no `--schedule`.
- **`--script` takes a bare filename**, resolved under `~/.hermes/scripts/`.
  An absolute path is rejected at the API boundary by `_validate_cron_script_path` (`tools/cronjob_tools.py`), which exists to stop prompt injection aiming a job at an arbitrary file.
  There is no `--command`.
- **`--no-agent`** is spelled as it looks.
- **`--deliver local` is set deliberately, not left to the default.**
  `local` resolves to **zero delivery targets** (`_resolve_delivery_targets` in `cron/scheduler.py` returns `[]` for it), so the script's stdout is recorded against the job and sent to no messaging platform.
  That is what this job wants: it pushes its own verdict to uptime-kuma, so any delivery target would put a duplicate into a chat every morning.
  `local` is already the default, so the flag changes no behaviour — it is written down so the intent survives a change of default, and because an omitted `deliver` makes the CLI print a "will NOT be delivered back into this session" notice that reads like a fault and is not one.

Two things follow from the job living inside the agent rather than in systemd:

- **The push now proves the default gateway executes.**
  A wedged-but-running `hermes-gateway` used to be invisible to every check on this page; a beat arriving at all means its scheduler ran a subprocess.
  This proves scheduler execution in the shared gateway, not each profile’s mailbox or worker health.
- **The cron store is agent state, not a file this repository owns.**
  A lost job produces silence until the [configured window](uptime-kuma.md#monitor-list) expires.
  `hermes cron list` is the check; run it after any restore.

### 6. Install the sandbox refresh job

The weekly job that replaces stale docker sandbox containers, so the image a live sandbox was created from does not drift behind the tag it was pulled from.
It is a second `no_agent` cron job in the same store as step 5, and it needs no monitor, no token and no vault item.

```sh
scp hermes-vm/scripts/hermes-sandbox-refresh.sh \
  hermes@hermes.cynexia.net:/home/hermes/.hermes/scripts/hermes-sandbox-refresh.sh
ssh hermes@hermes.cynexia.net 'chmod 0755 /home/hermes/.hermes/scripts/hermes-sandbox-refresh.sh'
```

```sh
/home/hermes/.local/bin/hermes cron create --name hermes-sandbox-refresh \
  --no-agent \
  --script hermes-sandbox-refresh.sh \
  --deliver local \
  '15 5 * * 0'
```

The four details under step 5 apply unchanged — the schedule is positional, `--script` takes a bare filename, `--no-agent` is spelled as it looks, and `--deliver local` is written out rather than left to the default.
`local` carries more weight here than it does there: this job pushes to nothing at all, so its stdout summary is only ever read out of the run record, and any delivery target would put that summary into a chat every Sunday.

Then run it once and read the result, because the run record is the only place a `no_agent` run reports:

```sh
/home/hermes/.local/bin/hermes cron run <job_id>
/home/hermes/.local/bin/hermes cron runs <job_id>
```

A run that finds nothing stale is the normal result and a pass, not a no-op to investigate.

**What the job does, and what it refuses to do.**
It reads the docker-backend profiles out of the live config, so no profile is named in it — which is how `hal` joined on the day it migrated, and `safer_web_reader` on the day the managed scope pinned it, with no edit here either time.
It `docker pull`s each distinct configured image on **every** run: there is deliberately no global "the digest has not moved, exit early", because comparing per container is what lets a container skipped one Sunday be replaced the next.
Then, per container found by its `hermes-profile` label, it compares the container's image id with the pulled tag's.
A container whose id matches is left alone.
A stale container that is **not running** is removed outright — the 04:45 reboot leaves sandboxes `exited` exactly when the Sunday run fires, and an exited container is not busy.
A stale container that **is** running is removed only when its profile is idle.
A run that removed at least one container finishes with a dangling-image prune, `until=168h`.
**Any read that fails anywhere means skip, never remove.**

**Idle is a conjunction, and `active_agents` alone is not it.**
The dashboard API at `http://127.0.0.1:9119/api/status?profile=<p>` is read as busy unless `gateway_running` is true, `gateway_state` is `running`, `gateway_busy` is false, and `active_agents` **and** `active_sessions` are both zero.
`active_agents` is a per-turn flag: on a profile in the middle of a long task it reads 0 between turns, and a 55-second zero window was measured on a busy profile on August 29, 2026.
That verdict is then ANDed with `docker top` showing nothing beyond the container's own init, because background terminal processes run inside the sandbox and are deliberately not counted in `active_agents`.

**The job does not see itself as busy.**
A `no_agent` run creates no session row and does not bump the persisted `active_agents` — read in the source on August 29, 2026 — but that is an upstream implementation detail rather than a contract, and a chat turn ending on the wrong side of the read can still leave a stale +1.
Both of those fail in the same direction — a false *busy* — so the job skips and tries again next Sunday.

**Nothing watches this job, by design.**
It pushes to no monitor: a stale sandbox image is neither lockout nor data loss, and the containment boundary is the host kernel rather than the sandbox userland.
Nothing monitors the refresh job's own execution; failures remain visible in its run history.

### 7. Pin the docker terminal backend

Two files: the managed-scope config, which is root-owned and pins the backend for every profile, and the helper that finishes a new profile's own configuration.
What the settings do, and what a sandbox looks like once they are live, is [The docker terminal sandboxes](#the-docker-terminal-sandboxes).

```sh
ssh hermes@hermes.cynexia.net 'sudo mkdir -p -m 0755 /etc/hermes'
scp hermes-vm/etc/hermes/config.yaml hermes@hermes.cynexia.net:/tmp/hermes-managed.yaml
ssh hermes@hermes.cynexia.net 'sudo install -m 0644 -o root -g root /tmp/hermes-managed.yaml /etc/hermes/config.yaml'
scp hermes-vm/scripts/hermes-profile-docker-setup.sh \
  hermes@hermes.cynexia.net:/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh
ssh hermes@hermes.cynexia.net 'chmod 0755 /home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh'
```

### Managed scope and restore fallback

The installed `/etc/hermes/config.yaml` pins Docker, host UID and `/workspace` in every profile.
Core applies these settings after the profile YAML and environment.
The nightly backup excludes `/etc`. Keep `TERMINAL_ENV=docker` in **every** profile so an incomplete restore cannot silently select the host terminal.
Before admitting work, reinstall the managed file and run the setup helper with `--policy-only` in every home.
It verifies effective scope and preserves each image, including the reviewer’s signed image, without adding mounts.

**The repository copy is the only durable record.**
The nightly `hermes backup` zip covers `~/.hermes` and nothing under `/etc`, and `hermes update` never touches `/etc` either, so this file survives a rebuild only by being copied back from `hermes-vm/etc/hermes/config.yaml`.
It follows the same pattern as the apt configuration in [step 8](#8-install-unattended-upgrades): repository is the source, the VM holds an installed copy.

Keep volume lists per profile. See [Docker mounts](#the-docker-terminal-sandboxes).

### 8. Install `unattended-upgrades`

Four files, and **two of them do not install where they live in the repository**:

| Repository path | Installs to |
|---|---|
| `hermes-vm/etc/apt.conf.d/20auto-upgrades` | `/etc/apt/apt.conf.d/20auto-upgrades` |
| `hermes-vm/etc/apt.conf.d/52unattended-upgrades-local` | `/etc/apt/apt.conf.d/52unattended-upgrades-local` |
| `hermes-vm/etc/systemd/apt-daily.timer.d/override.conf` | `/etc/systemd/system/apt-daily.timer.d/override.conf` |
| `hermes-vm/etc/systemd/apt-daily-upgrade.timer.d/override.conf` | `/etc/systemd/system/apt-daily-upgrade.timer.d/override.conf` |

**A naive recursive copy of `hermes-vm/etc/` lands the two drop-ins under `/etc/systemd/apt-daily.timer.d/`, where systemd never looks and they silently do nothing.**
Copy them one at a time, or the schedule stays at Debian's default and nothing says so.

```sh
sudo systemctl daemon-reload
```

### 9. Verify the install

Check each of these once.
Every one of them fails silently if it is wrong.

1. **The package sources resolve to security-only entries.**
   The `#clear` directive is load-bearing, not future-proofing: Debian's shipped `50unattended-upgrades` leaves three patterns uncommented and the first matches `label=Debian`, which is every package in stable.
   Confirm exactly two patterns come back, both `label=Debian-Security`:

   ```sh
   apt-config dump Unattended-Upgrade::Origins-Pattern
   ```

2. **Each apt timer shows exactly ONE calendar entry**, not two.
   The empty `OnCalendar=` line in each drop-in is what replaces the vendor schedule instead of adding to it:

   ```sh
   systemctl show apt-daily.timer -p TimersCalendar
   systemctl show apt-daily-upgrade.timer -p TimersCalendar
   systemctl list-timers apt-daily.timer apt-daily-upgrade.timer
   ```

3. **The reboot hook is armed.**
   Confirm `Automatic-Reboot` is `true` and `Automatic-Reboot-Time` is `04:45`, and that `/sbin/shutdown` exists — `unattended-upgrade` does not reboot directly, it hands that literal time to `shutdown`:

   ```sh
   apt-config dump Unattended-Upgrade::Automatic-Reboot
   apt-config dump Unattended-Upgrade::Automatic-Reboot-Time
   ```

4. **The stamp file refreshes after a real run.**
   Note its mtime, force a run, and confirm the mtime moved.
   A stale stamp can indicate that the timer did not run:

   ```sh
   stat -c '%y' /var/lib/apt/periodic/unattended-upgrades-stamp
   sudo systemctl start apt-daily-upgrade.service
   stat -c '%y' /var/lib/apt/periodic/unattended-upgrades-stamp
   ```

   **Never reach for `unattended-upgrade --dry-run` to check on the stamp, because a dry run writes it.**
   Verified August 27, 2026: a dry run completes through the same `write_stamp_file()` as a real one.
   A dry run can make a dead timer's stamp look current.

   **The check also resists being run twice in a day**, which is not a fault.
   `apt.systemd.daily` guards its `unattended-upgrade` call with a **day-granular** interval — midnight today against midnight of the stamp's day — so once the stamp carries today's date a forced run is skipped and the mtime stays put.
   On a machine whose stamp is already fresh, confirm the mechanism tomorrow instead, by checking that its date has advanced.

5. **Check the VM uses UTC for maintenance.**
   The VM maintenance schedules use UTC; Hal’s house check uses Europe/London.
   A timezone drift can move maintenance into the reboot window:

   ```sh
   timedatectl | grep 'Time zone'
   ```

6. **Both cron jobs exist, and their next runs are 05:45 daily and 05:15 on Sunday.**
   The jobs live in the agent's own store, so nothing in this repository proves they are there:

   ```sh
   hermes cron list
   ```

7. **The token actually reaches the gateway-owned script.**
   Check the liveness job in `hermes cron list` is enabled and no-agent, then pass its ID to `cron.jobs.trigger_job` in the selected runtime.
   Read its gateway-owned result and the existing uptime-kuma heartbeat; require `verdict=ok units=2/2 webapp_http=200`.
   Do not substitute CLI `cron run`: it can resolve a fresh secret environment while the scheduled gateway still holds the old one.
   The scheduler uses bash for `.sh` files; lint remains POSIX sh.

8. **Every profile retains its actual Docker policy and selected image.**
   Run the helper's scope assertion for default and every profile, rather than `config get`:

   ```sh
   helper=/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh
   "$helper" default --policy-only
   for profile_home in /home/hermes/.hermes/profiles/*; do
     [ -d "$profile_home" ] || continue
     "$helper" "${profile_home##*/}" --policy-only
   done
   ```

   This persists the Docker fallback and profile image and verifies `build_profile_terminal_scope` for each profile.
   The disposable regression test is `hermes-vm/scripts/test_hermes_profile_policy.py`; run it under the selected PM runtime.

**Expect a reboot the first night after installing.**
Before the first install the VM has a pending kernel reboot — an uptime over four days and a kernel image in the reboot-required list — and nothing has been arming an automatic reboot, because the drop-in that arms it is part of this install.
So the first 04:45 window clears that backlog — correct behaviour, not a fault.

## Creating a profile

Adding a Hermes profile to this VM, in order.
Check the new home before allowing work. Profile creation can introduce defaults the operator did not select.
**Choose admission before creation:** either stop the shared gateway for the ordinary in-place flow, or use the fully staged native hot-add described in [Security reviewer operation](#security-reviewer-operation). Never expose a half-configured profile to live discovery. Configure terminal policy, platform disables and credentials before admission.

Mailbox, secret and email steps are conditional. Isolated workers still need explicit mounts, adapter disables, admission and verification; do not run the ordinary workspace helper on them.

### 1. Create the profile

Create a clean profile without inheriting default configuration.
Inspect `<profile home>/skills/` after creation for bundled packs.
Delete the directories the profile does not need, and **keep `<profile home>/skills/.bundled_manifest`** — that file is how `skills_sync` remembers a deletion, so a pack removed with the manifest intact stays removed instead of being restored on the next sync.

### 2. Copy the terminal policy

Run `/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh <name> --policy-only` before any work is admitted.
This sets the Docker fallback and profile image without adding volumes. Run it for isolated workers too.
See [managed scope and restore fallback](#managed-scope-and-restore-fallback).
The live multiplexer discovers new profiles on create/delete and periodic rescan, so establish platform disables and credentials before letting a new profile receive work.

### 3. Disable the platforms this profile will not use

**Before restarting the shared gateway:**

```sh
/home/hermes/.local/bin/hermes -p <name> config set platforms.telegram.enabled false
/home/hermes/.local/bin/hermes -p <name> config set platforms.api_server.enabled false
```

**A new profile can inherit base platform credentials from `~/.hermes/.env`**, so a profile that has configured nothing still starts with the default profile's platform credentials.
Left enabled, it connects Telegram with the default profile's token, which the API rejects as `token already in use`, and it binds the default `api_server` port 8642, which fails as `address already in use`.
Disabling them afterwards fixes it, but the shared gateway may encounter those collisions until you do.

### 4. The mailbox, if the profile will use email

The mailbox has to exist before step 6 can connect to it.

Create `<name>@cynexia.io` at Purelymail.
That is a manual step in the Purelymail admin today; Purelymail also has an API, and the key and a pointer to its specification are stored at `op://Homelab/purelymail/api_key` and `op://Homelab/purelymail/api_spec`.
Nothing in this estate automates mailbox creation, and this step is not the place to start: the API is named so a future automation knows where to look.

Then record the credential as a 1Password item, and give the mailbox the password from it:

```sh
op item create --category login --vault hermes --title purelymail-<name> \
  --generate-password='letters,digits,symbols,32' \
  'username[text]=<name>@cynexia.io'
```

**Type the fields explicitly**, as AGENTS.md requires of every `op item create`: a bare `field=value` is stored **concealed**, and the address is an ordinary identifier rather than a secret, so it is `[text]`.
Read the generated password back with `op read` when Purelymail asks for it, and never echo it.

**The two vaults differ deliberately.**
The API key is estate administration and belongs in `Homelab` with the operator's other administrative credentials.
The per-agent mailbox credential belongs in `hermes`, because that is the only vault the VM's own service account can read — the same reasoning as [step 3 of the install](#3-create-the-monitor-and-store-its-token).

### 5. Secrets, if the profile needs any

```sh
/home/hermes/.local/bin/hermes -p <name> config set secrets.onepassword.enabled true
```

Then set `secrets.onepassword.env` to the map of environment-variable name to `op://vault/item/field` reference the profile needs, as [step 4 of the install](#4-inject-the-token-into-the-default-profile) does for the default profile.
The **operator** adds `OP_SERVICE_ACCOUNT_TOKEN` to the profile's own `.env` by hand; that value goes nowhere else, and no agent handles it.

**Give every variable in that map a name no other profile uses.**
Prefix each name with the profile's own name, and use the prefixed name in every `${...}` placeholder that consumes it.
Inspect each profile’s secret mapping by variable name only.
The prefix is the **profile** name, not the mailbox name — the default profile reads `kairos@cynexia.io` and its prefix is still `DEFAULT_`.

The multiplexed gateway holds several profiles’ secret scopes in one process.
`_interpolate_env_vars` in `tools/mcp_tool.py` resolves a `${VAR}` placeholder through `agent.secret_scope.get_secret`, which reads the secret scope installed on the current context and can fall back to the process environment on a miss. Multiplex mode is now enabled; keep the unique secret names rather than assuming it repairs every caller.
Either of those can be holding another profile's value for a name that more than one profile declares, and nothing in the resolution reports the mismatch.
A name only one profile declares cannot resolve to the wrong account: it resolves correctly or it stays a literal placeholder, which fails loudly at the first call.
This is a workaround for a hermes-agent defect, filed upstream as [hermes-agent issue 2](https://github.com/mnbf9rca/hermes-agent/issues/2); the prefixes stay until that is fixed.

**A name several profiles share is only safe when every profile points it at the same item.**
`HERMES_DASHBOARD_SESSION_TOKEN`, `HINDSIGHT_API_KEY` and `API_SERVER_KEY` are shared on purpose and must not be prefixed: each resolves to one `op://` reference estate-wide, so resolving it through another profile's scope returns the same value.
The rule bites on a name that means a *different* secret in each profile, which is what a per-mailbox credential is.

A shared name once supplied the default mailbox password to emh’s mail MCP process. Account discovery succeeded while authenticated mail failed.

**The `EMAIL_*` names are read verbatim and cannot be prefixed.**
The email adapter and gateway config reader use these fixed names through profile-aware secret getters:

```
EMAIL_ADDRESS          EMAIL_IMAP_HOST   EMAIL_SMTP_HOST   EMAIL_ALLOWED_USERS       EMAIL_HOME_ADDRESS
EMAIL_PASSWORD         EMAIL_IMAP_PORT   EMAIL_SMTP_PORT   EMAIL_ALLOW_ALL_USERS     EMAIL_HOME_ADDRESS_NAME
EMAIL_POLL_INTERVAL    EMAIL_AUTHSERV_ID EMAIL_TRUST_FROM_HEADER                     EMAIL_HOME_ADDRESS_THREAD_ID
```

Sources: `plugins/platforms/email/adapter.py` and `gateway/config.py` in the installed hermes-agent checkout.
Some non-secret settings also have YAML equivalents; `EMAIL_PASSWORD` itself has no configurable name or password-key alternative.
**Only `EMAIL_PASSWORD` is affected by the prefix rule**, because it is the only one of them that comes from the 1Password map; the rest are non-secret settings the profile's `.env` carries, and `.env` is per-profile and never shared.
So a profile running `platforms.email` keeps a verbatim `EMAIL_PASSWORD` entry **as well as** its prefixed one, both against the same `op://` reference.
The shared gateway constructs and connects each secondary email adapter inside that profile's `_profile_runtime_scope`.
The adapter reads `EMAIL_PASSWORD` through `gateway.platforms._shared.get_scoped_secret` and saves it on that adapter instance.
A missing value in an active secondary profile scope does not fall back to another profile's process environment.
The unscoped default adapter uses the default profile's environment.
This profile scoping, rather than a separate gateway process, keeps the fixed credential name local to its mailbox.
The mail MCP server still uses the prefixed name.

**The pattern a new email profile copies**, with `<PREFIX>` the profile name upper-cased and `<name>` the mailbox:

```yaml
secrets:
  onepassword:
    env:
      <PREFIX>_MAIL_USERNAME: op://hermes/purelymail-<name>/username
      <PREFIX>_EMAIL_PASSWORD: op://hermes/purelymail-<name>/password
      EMAIL_PASSWORD: op://hermes/purelymail-<name>/password    # verbatim, for the platform adapter
mcp_servers:
  mail:
    env:
      MCP_EMAIL_SERVER_EMAIL_ADDRESS: ${<PREFIX>_MAIL_USERNAME}
      MCP_EMAIL_SERVER_PASSWORD: ${<PREFIX>_EMAIL_PASSWORD}
```

The four deployed mail profiles also carry a `<PREFIX>_MAIL_PASSWORD` entry against the same password reference.
Nothing consumes it — it is the renamed remains of the pre-fix `MAIL_PASSWORD` — so a new profile does not need it.
`web_watcher` carries the prefixed names with no `mcp_servers` block at all, for uniformity: it runs the email platform but no mail MCP server.

**A restart is what applies any of this**, because the 1Password provider resolves the map at start.
Restart the shared gateway and refresh the dashboard if it has cached the previous settings.
Read the profile’s `1Password: applied N secrets` log; compare N with that profile’s configured secret map.

Mail profiles also need an explicit `EMAIL_AUTHSERV_ID` pin established from the topmost Authentication-Results header using read-only IMAP sampling. The current Purelymail profiles use `purelymail.com`; an empty mailbox remains unverified until its first permitted message.

### 6. The email platform, if wanted

The deployed profiles keep email settings in `.env`; the adapter also accepts several non-secret settings through `platforms.email.extra`.
Put `EMAIL_ADDRESS`, `EMAIL_IMAP_HOST`, `EMAIL_SMTP_HOST` and `EMAIL_ALLOWED_USERS` in the profile's `.env`, let `EMAIL_PASSWORD` arrive through the 1Password map from step 5, and then:

```sh
/home/hermes/.local/bin/hermes -p <name> config set platforms.email.enabled true
```

Keep each setting in one place.
The native adapter gives scoped environment values precedence over the corresponding YAML address and host settings.
`EMAIL_PASSWORD` still comes from the profile secret map, not `platforms.email.extra`.

### 7. The standard docker mounts, for a trusted profile only

```sh
/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh <name>
```

The helper adds the profile workspace at `/workspace` and preserves existing custom mounts.
Skip it for an isolated worker, which is the `safer_web_reader` pattern ([safer-web-reader.md](safer-web-reader.md)): that profile deliberately has no `docker_volumes` of its own and takes the platform's per-profile sandbox workspace instead.

The helper synchronizes YAML volumes to the profile environment. Recreate only idle containers with stale mounts and verify a fresh Webapp session.
See [The docker terminal sandboxes](#the-docker-terminal-sandboxes).

#### Hal: read-only tool-result spillover

Hermes saves large tool results under `$HERMES_HOME/cache/spillover` and can return that host path to a card worker.
For Hal spillover access use one read-only identity bind for its own tool results.
This exposes only Hal's own tool results; the reader profile and other profiles get no additional mount.

1. Preserve Hal’s existing YAML `terminal.docker_volumes` entries.
2. Append `/home/hermes/.hermes/profiles/hal/cache/spillover:/home/hermes/.hermes/profiles/hal/cache/spillover:ro`.
3. Run `/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh hal --sync-mounts` to mirror the list into `.env`.
4. Compare effective terminal scope with the saved YAML mounts.
5. Let fresh card workers use the new scope.
6. Recreate only idle stale Hal containers, preserving their host-backed home and workspace.
7. Check the exact bind has `RW=false`.
8. Read a known spillover file through Hal’s sandbox.
9. Confirm a write through that bind fails.

The native `/root/.hermes/cache/spillover` alias alone did not cover the host path handed to Hal on 19 October.
Do not mount a whole profile home, board database, other profile’s cache or credential directory.
A spilled `kanban_show` reader result is still untrusted data when Hal reads it with `read_file`.

### 8. Shared gateway admission

Do not create a `hermes-gateway-<name>` unit. Upstream multiplexing discovers profiles automatically; the one `hermes-gateway` unit serves messaging and worker contexts.
Configure only the intended adapters. Where supported by the installed runtime, a new fully configured profile can be published atomically and admitted through native `gateway/run_profile_reconcile.py` plus `hermes_cli.profiles._notify_multiplexer(name)`, without a shared restart. Stage it outside live discovery first. A worker-only profile has no messaging adapters and needs no separate unit.
Restart the shared gateway when a change requires startup discovery.
The daily check counts the shared gateway and dashboard.

### 9. Verify

```sh
tail ~/.hermes/logs/gateway.log
/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh <name> --policy-only
```

The shared root log names connected profile adapters. The helper asserts the actual `build_profile_terminal_scope` policy, including the selected image. For a worker-only profile, prove admission with its own real ticket and inspect its disabled adapters; absence of a connection line is expected. Verify changed mounts inside a fresh sandbox.

## unattended-upgrades

Security-only, by the two `Origins-Pattern` entries in `/etc/apt/apt.conf.d/52unattended-upgrades-local`.
The estate's other update surfaces — keel, Renovate, the update session — cover feature upgrades; this one exists for kernel and library CVEs.

**Only the second pattern matches anything on Debian 13.**
Since bullseye the security archive carries its own codename (`n=trixie-security`), so `codename=${distro_codename},label=Debian-Security` matches nothing.
It is the vendor idiom, kept deliberately for archive migration — but it means a typo confined to the second line alone leaves **zero** security patching behind a stamp file that still looks fresh.
Edit the two together and re-run the `apt-config dump` above.

**Why `#clear` precedes `Origins-Pattern`.**
For a scalar the last assignment wins, so a `52` file overrides `50`.
`Origins-Pattern` is a **list**, and a later block *appends* to whatever `50` already declared.
Without the clear, apt reports five patterns including `label=Debian` — the whole stable archive — and `unattended-upgrades` would install all of it and then reboot the machine at 04:45.
The clear is the single thing making this policy security-only.
Do not delete it as redundant.

### The schedule

| Time (UTC) | What runs | Why there |
|---|---|---|
| 02:00 | `hermes-pull` SSHes in for the nightly zip | Cluster-side, done well before 02:30 |
| 03:00 | The restic sweep | Cluster-side; does not touch this VM |
| 03:30 (+0–10 min) | `apt-daily.timer` refreshes the package lists | `unattended-upgrade` installs only from the cache and never refreshes the lists itself |
| 04:00 (+0–10 min) | `apt-daily-upgrade.timer` runs `unattended-upgrade` | Leaves a 35-minute margin before the reboot |
| 04:45 | Automatic reboot | Reboot is **on**, by operator decision, August 26, 2026 |
| 05:15, Sundays only | `hermes-sandbox-refresh`, as a cron job inside the default gateway | **Between** the reboot window and the daily check: the reboot has already left the sandboxes `exited`, which is the cheapest state to replace them in, and the removals are done before anything reports on the VM. Weekly; upstream desktop floats and the reviewer uses its separately configured derived image |
| 05:45 | `hermes-app-alive`, as a cron job inside the default gateway | **One hour** after the reboot, so the reboot has finished and the lingering user units have come back before anything looks at them |

Hal’s separate house-check schedule is 09:00 Europe/London, outside this UTC maintenance table.
Check profile cron expressions separately from systemd timer jitter.
Catch-up after a missed window comes from the scheduler's ticker picking up past-due jobs instead.

Both apt drop-ins set `FixedRandomDelay=true`, so the offset is derived from the machine ID and unit name rather than re-rolled nightly.
The gap between the refresh and the install is then a constant for this machine, and `systemctl list-timers` can be read once and still trusted tomorrow.

**The jitter is 10 minutes, not Debian's hour, and that is a reboot correctness matter rather than a tidiness one.**
`unattended-upgrade` hands the literal `04:45` to `shutdown`, and systemd resolves a time that has already passed to the same time **tomorrow**.
An upgrade still running at 04:45 does not delay the reboot by minutes; it slips it by 24 hours, and the kernel sits installed-but-not-running for a day.

**The two apt jobs share a lock, and the waiter blocks for up to an hour.**
A 03:30 refresh that overruns past 04:00 makes the upgrade **block** rather than fail.
That is the safe behaviour — nothing installs against half-refreshed lists — but the block eats into the 35-minute margin before the reboot.
If `systemctl list-timers` shows the upgrade starting late, look at the refresh run's duration first.

### Why nothing watches apt directly

There is no `-success` file and nothing creates one.
`unattended-upgrade` writes `/var/lib/apt/periodic/unattended-upgrades-stamp` for itself in `write_stamp_file()`, and it writes it on a run that found **nothing to do** just as readily as on one that installed everything.
It writes it on a `--dry-run` too, so a dry run is never a way to inspect the stamp — see step 9 of the install.
The other files in that directory belong to `apt.systemd.daily` and are not this.

So the stamp proves the timer fired, not that anything was patched.
There is no stamp-age alarm after removal of the application update runbook.
That is accepted.
The VM has no MTA, so `unattended-upgrades` mail would be a silent failure; the journal is the record.

## What the daily check does not watch

This section describes `hermes-app-alive`; the [Hal house-check limits](hal-daily-check.md#what-this-check-does-not-watch) are separate.

The daily check verifies both user units, a fresh PM import of `run_agent` and the Webapp’s local HTTP listener. A beat proves the default gateway scheduler executed.
It makes **no chat turn**, memory write, adapter login or reader-containment test.
A secondary profile can fail while the shared process remains active; neither a unit count nor the aggregate runtime record proves each mailbox works.
A fresh import can succeed while a long-lived process has stale modules: restart affected serving processes after repair and use actual authenticated panels.
Hindsight's backend canary checks the backend, not every profile's admission/bank credentials or asynchronous retain path.
A failed reader plugin or changed dispatch surface can leave research unavailable or widen its capabilities with every scheduled monitor green.
Check [Kuma’s retry settings](uptime-kuma.md#monitor-list) for the silence window. The external dashboard check can catch a dead VM sooner.
Losing any cron job is agent-state loss: the alive job eventually alarms by silence, while refresh and reviewer cleanup have no heartbeat. Read the default, Hal and reviewer cron stores after restore.
The daily check says nothing about apt timer age, Docker images, busy sandboxes or the weekly refresh's success; its run history remains the diagnostic record.
No extra monitors were added.

## What moving the check inside hermes traded

The check used to be a systemd user timer with a service unit and an environment file holding the push URL.
Three things changed with it, and two of them cost something.

**Gained: the default gateway is now exercised** — the detail is in [step 5](#5-create-the-daily-checks-cron-job) and [what the daily check does not watch](#what-the-daily-check-does-not-watch).

**The job needs no separate environment file.**
The old environment file lived under `~/.hermes` and rode the nightly `hermes backup` zip to the `hermes-dumps` PVC and on to B2.
The gateway resolves the token at startup. Protect its 1Password cache like other credential files.
That is hygiene rather than incident response: the push token is a tier-2 spam-target identifier, not a secret, so its old exposure needs no rotation and no honesty-box row.

**Cost: the hang bound is weaker.**
The service unit set `TimeoutStartSec=120`, so a wedged run failed rather than sitting there.
A no-agent cron subprocess is bounded instead by the scheduler's `script_timeout_seconds`, which defaults to **3600** (`hermes_cli/config_defaults.py`, overridable through `cron.script_timeout_seconds` or `HERMES_CRON_SCRIPT_TIMEOUT`) — an hour rather than two minutes, but bounded, and far inside the monitor's 24-hour heartbeat.
Every command in the script that reaches the network carries its own `-m 15`, so the residual exposure is a wedged `systemctl` or a wedged Python import rather than an unbounded wait.

**Cost: the schedule is agent state** — a systemd timer is a file this repository owns; a cron job is not.
The detail, and `hermes cron list` as the check, is in [Create the daily check's cron job](#5-create-the-daily-checks-cron-job).

## Facts about this VM

Recorded so nobody rediscovers them.

**`hermes` is not on the non-interactive ssh PATH.**
Check `command -v hermes` in the calling shell. Non-interactive PATHs can omit `~/.local/bin`.
Call `/home/hermes/.local/bin/hermes` — the published PM-aware launcher.
A `systemd-run --user` unit gets the same clean environment and needs the same absolute path.

**PM owns interpreter and dependency selection.**
Do not hardcode a store generation or revive the legacy venv. Resolve the current project interpreter through upstream's PM APIs when running diagnostics; use the guarded canonical helper for deep imports.

**Updater restart coverage is not a substitute for explicit runtime verification.**
After a core update, verify the gateway, Webapp and dashboard. Restart affected processes to load updated modules.

**A Hermes process discovers an MCP server's tools once, when it connects, so a tool added to a server is invisible to every already-running Hermes process until that process restarts.**
Nothing re-lists tools on a live connection, and neither the server's own restart nor a reconnect re-runs discovery, so the stale process keeps serving the tool list it captured — which is how the `how-to-use-health-data` tool added to the health MCP server on September 4, 2026 stayed missing on September 5.
Restart the shared gateway and dashboard. Verify an authenticated Webapp tool call.
Verify the dashboard through its authenticated MCP test action, as above.
A fresh `tools.mcp_tool` line, `MCP server '<name>' (HTTP): registered N tool(s): …`, names the discovered tools and supports that evidence.
Connections can be lazy, so an absent line immediately after restart does not establish a failure.

Log destinations follow the active profile and logging handlers, so the base `HERMES_HOME` does not identify every destination.
Shared profile logs omit PID attribution, so a line in one file alone does not prove which service wrote it.
Use successful live actions instead of changing logging configuration or investigating an absent line after those actions pass.

**Update snapshots live in `~/.hermes/backups/`**, not `~/.hermes/pre_update_backups/` — an earlier draft of this design named the second path and it does not exist.
Check `du -sh ~/.hermes/backups` and review retention before relying on a specific snapshot.

The dashboard cron panel uses the default API server on port 8642.
Keep that listener when changing the browser interface. Disabled per-profile API settings are separate.
See [network access](homelab.md#network-access) for the LAN trust boundary.

**Profile-prefixed webhook routing now follows multiplex mode.**
Only verify `/p/<profile>/` callers where that adapter is actually configured; do not assume the aggregate gateway state lists secondary mailbox connections.

**`/var/lib/docker` is a disk of its own, and nothing backs it up.**
A separate virtio-scsi disk on the thick-LVM vmdata pool (SCSI 1, discard and SSD emulation on) was added to VM 103 on August 29, 2026, formatted `mkfs.ext4 -m 0 -L dockerdata` and mounted at `/var/lib/docker` from `/etc/fstab` by UUID, with `defaults,nofail,x-systemd.device-timeout=30s 0 2`.
Three of those choices are deliberate and should survive a rebuild.
`nofail` with the 30-second device timeout keeps a dead data disk from hanging the boot: the VM must come back without docker rather than not come back.
`-m 0` drops the 5% root reserve, which exists to keep a full root filesystem usable and buys nothing on a disk holding only images and containers.
And **Proxmox Backup is off for this disk**, because everything on it is re-pullable — images come from a registry, and a sandbox container is recreated on demand.
The durable sandbox state is not here: it is under `~/.hermes` on the root disk, which the nightly zip covers.

Check `findmnt /var/lib/docker`, `df -h / /var/lib/docker`, `docker context show` and `docker info --format '{{.DockerRootDir}}'` before cleanup.

### The docker terminal sandboxes

Treat the following as the managed policy to check against `/etc/hermes/config.yaml` and the effective profile configuration. Quarantine must exclude terminal access even when a Docker backend is configured.

| Setting | Value | Source |
|---|---|---|
|`terminal.backend`|`docker`|Managed config and profile environment fallback|
|`terminal.docker_image`|`nousresearch/hermes-sandbox:desktop`; reviewer uses its signed derived stable image below|Profile image, then env fallback, then upstream default; no managed image pin|
|`terminal.docker_run_as_host_user`|`true`, uid 1000|Managed config|
|`terminal.cwd`|`/workspace`|Managed config|
|`terminal.docker_volumes`|Workspace and custom mounts|Profile only|

The managed file is root-owned 0644 in a 0755 directory.
Use `docker image inspect --format '{{json .RepoDigests}}' <image>` and compare with the active container image before reclaiming anything.

The default profile's workspace is `/home/hermes/.hermes/workspace`, created for this; every other profile's is `workspace` inside its own profile home.
A settings change takes effect on the next admitted profile turn or after restarting the shared gateway when startup discovery is involved.

**Interactive profile mounts**

The Webapp stages browser files in the sending profile’s `uploads/` directory.
Gateway `file.attach` copies them to the session owner’s `attachments/` directory.
Core mounts that directory read-only at `/root/.hermes/attachments`. No shared inbox is needed.

| Entry | Why |
|---|---|
| `<workspace>:/workspace` | The sandbox's working directory, matching `terminal.cwd` |
| `<workspace>:<workspace>` | Only for approved profiles that require an absolute host path |
| HAL only: `<scripts>:<scripts>:rw` | Shared script directory at `/home/hermes/.hermes/profiles/hal/scripts/`; the live daily runner is Hal-owned; the repository holds a snapshot |
| HAL only: `<spillover>:<spillover>:ro` | Oversized tool results at `/home/hermes/.hermes/profiles/hal/cache/spillover/`, readable at the host path returned to the worker |

The setup helper adds only the workspace at `/workspace` in ordinary mode.
Use `--sync-mounts` for existing YAML lists, including reviewer report binds.
It updates `TERMINAL_DOCKER_VOLUMES` without adding a mount or changing policy.
After editing configuration, verify secret placeholders survived without printing resolved values.

**Containers are created lazily, per (profile, task-id), so one profile can own several at once.**
Each is named `hermes-<hex>` and labelled `hermes-profile:<name>` and `hermes-task-id:<id>`.
The label is what tooling selects on; the name carries nothing.
Hermes mounts the profile workspace at `/workspace`, along with skills, caches and attachments — and a **host-backed home**: `/home/hermes/.hermes/sandboxes/docker/<task-id>/home` is mounted as `/root` in the container and is writable at host uid 1000.

**The workspace, home and explicitly mounted writable directories are durable.**
Anything written elsewhere in the container filesystem is lost when the container is recreated, so a user-level package install that lands under the mounted home survives a recreation and one that lands in `/usr` does not.
The workspace, home and HAL scripts sit under `~/.hermes`, so they ride the nightly `hermes backup` zip.

**Remove only proven-idle sandboxes after checking persistent mounts and disposable writes.**
The next terminal call builds a new container from the local image, with no gateway restart involved.
That is also the whole of the image-update mechanism: a `docker pull` never touches an existing container, so **removal and recreation is the update**, which is what `hermes-sandbox-refresh` exists to do.

**The upstream desktop reference is a floating tag, deliberately.**
Upstream rebuilds the floating `desktop` image, and the weekly pull-and-replace is how those arrive.
The sandbox userland is hygiene, not the containment boundary — the boundary is the host kernel and runc, patched nightly by `unattended-upgrades`.
For HAL, the writable scripts bind lets sandbox-written code run on the host as `hermes`, with access to every profile's secrets, so the boundary is HAL's own judgement over what it reads.

**`no_agent` cron scripts are unaffected by any of this.**
The scheduler runs them as plain host subprocesses (`subprocess.Popen` in `cron/scheduler.py`), so `hermes-app-alive` still runs on the host and reports on the host whatever a profile's terminal backend is set to.

### HAL's own script cron jobs

Find Hal’s jobs in `~/.local/bin/hermes -p hal cron list`. Check the entry point and delivery target in that profile, especially after retiring a browser or restoring a schedule.

Hal’s script directory is `/home/hermes/.hermes/profiles/hal/scripts/`.
It contains the installed repository files and can also contain legacy agent-authored scripts.
Its config adds one writable identity bind:

```yaml
terminal:
  docker_volumes:
    # Keep the existing entries and append this HAL-only bind.
    - /home/hermes/.hermes/profiles/hal/scripts:/home/hermes/.hermes/profiles/hal/scripts:rw
```

The identity mount makes a sandbox edit visible at the same absolute path on the host.
A no-agent script job uses a relative filename.
The host gateway resolves it beneath HAL's own `scripts/` and executes it as the host `hermes` user, without a model turn.
The workspace's `/workspace` alias and host-path identity mount do not cover this directory.
A script written to the sandbox's `/root/.hermes/scripts/` instead lands in its persistent container home, not the scheduler's script directory.
The tool rejects absolute script arguments and paths escaping `scripts/`; changing `workdir` does not change lookup.

The gateway's profile terminal scope gives explicit YAML `terminal.docker_volumes` precedence over `.env`.
Keep Hal’s environment volume list synchronized with YAML using `--sync-mounts`.
Recreate only idle HAL containers; preserve their host-backed home and workspace.
An existing container retains its old bind layout until recreation.
Verify the scripts path through a fresh Hal Webapp session.
Preserve the live persona, allowlist and learned changes. Use the backed-up profile for recovery and compare targeted changes before restoring.

### Hal daily house check

See [the daily check contract](hal-daily-check.md) for the 09:00 Europe/London report, authenticated replies and conditions for automatic installations.

### Hal’s Home Assistant connection

On 15 December 2026, Hal’s `HA-MCP` entry switched to the native Home Assistant endpoint with Spook.
The endpoint is `https://homeassistant.cynexia.net/api/mcp`.
**That URL is not a secret and may be written plainly.**
The credential is the bearer token, which is a secret and is referenced only by its `op://` path.
For recovery use `op://hermes/homeassistant/token` for the existing hermes user. Resolve the bearer header at runtime. Keep the runner’s mapping separate from MCP.

The Home Assistant MCP add-on that Hal used before is retired.
Its URL embedded an access key, so the URL itself was a secret and was held in `HAL_HA_MCP_URL`; that key died with the add-on.
Do not restore the retired add-on mapping.
To investigate a timed restart, inspect the live Hal profile’s plugin registration and scheduled command, then check Home Assistant for the outcome.
Profile-level credentials can reach stdio children, including mail servers. Audit inheritance without printing values.
A 1Password cache can retain resolved credentials on disk.
Treat the cache as sensitive.
To rotate, create a replacement token in Home Assistant and update the shared 1Password field.
Allow the cache to expire, restart the shared gateway and verify both MCP access and the morning runner before revoking the old token in Home Assistant.

### The former Home Assistant event feed on `hal`

The native Home Assistant plugin was disabled and privately archived on October 18, 2026.
Its private rollback archive was deleted after operator acceptance on 24 October 2026.
Keep `HASS_TOKEN` unset so the old adapter stays off.

The old producer and its host-only credential adaptation were removed on 24 October 2026.

Before removal, an empty native watch list limited unsolicited HA event turns.
A nested `platforms.homeassistant.enabled: false` alone did not hold when `HASS_TOKEN` could re-enable the adapter.
Those historical settings are not the current restriction; restoring that plugin or token would reopen the gap.
Current reply-action scope is described in [Home Assistant access and mounts](hal-daily-check.md#home-assistant-access-and-mounts).
Code rollback applies [targeted inverse hunks from the change's diff](hal-daily-check.md#code-rollback).

### `hermes` CLI spellings

Check each spelling with the PM-aware launcher’s `--help`.

| Spelling | Note |
|---|---|
| `hermes secrets onepassword` / `op` / `1password` | **Aliases.** The help line reads `onepassword (op, 1password)`. Both spellings committed elsewhere in `docs/` are correct; there is nothing to fix |
| `hermes config show` | **Not** `config list` |
| `hermes -p <profile> memory off` | The first-class way to drop the external memory provider, rather than editing a config key |
| `hermes tools disable NAME... --platform api_server` | Disables a toolset. **Its default platform is `cli`**, so omitting `--platform` disables it somewhere other than where you meant |
| `hermes update --check` / `hermes update --plan` | The read-only pair. **`--check` exits 0 whether or not an update is available** — read its output, not its status. Neither names the ref it would install |

### Security reviewer sandbox image

Use the signed reviewer image for the isolated reviewer role, keeping YAML and the environment fallback consistent.

```text
ghcr.io/mnbf9rca/hermes-security-reviewer:stable
```

Compare the promoted digest with the running sandbox before relying on updated tools. Preserve the other profiles’ image choices.
The reviewer base deliberately trails their floating image by at least seven days.

`hermes-vm/sandbox-image/` builds `ghcr.io/mnbf9rca/hermes-security-reviewer` for linux/amd64 from a versioned `vX.Y.Z-desktop@sha256:...` base. It preserves the desktop runtime and adds ShellCheck, Bandit, Gitleaks, Semgrep, ruff, yamllint and CodeQL. Native release archives, including the CodeQL bundle, have committed SHA-256 checksums; `pyproject.toml` declares the four direct Python tools and `uv.lock` records their resolved closure and artifact hashes. A tag-and-digest-pinned uv image supplies `uv sync --locked --no-dev --no-build` into the tools venv; installation consumes the lock without resolving and must pass `uv pip check`. There are no runtime tool installs. Trivy and pip-audit are not included.

The image carries MCP 1.29.0 under Semgrep’s exact pin: [GHSA-84m7-p3x7-pcfv](https://github.com/advisories/GHSA-84m7-p3x7-pcfv) remains outstanding and unreachable because the reviewer never starts an MCP server; lock maintenance can pick up the fix once Semgrep permits it.

CodeQL uses the checksum-pinned Linux x64 bundle from `github/codeql-action`, retaining the CLI, Python security queries, shared dependencies and notices while removing other language packs/extractors. Python is exercised by the image gate: it creates a tiny database with `--language=python --build-mode=none`, runs `codeql/python-queries:Security/CWE-078/CommandInjection.ql`, and checks a command-injection finding plus a clean control. CodeQL does not cover shell. Use baked queries, a writable workspace copy and `--threads=1 --ram=1024`; never target builds, target-controlled queries/configs, custom extractors or runtime pack downloads. The paired Renovate attachment manager updates `CODEQL_VERSION` and `CODEQL_SHA256` together under the existing seven-day rule.

Commands are linked into `/usr/local/bin`, because Hermes's login-shell environment resets PATH. `/etc/hermes-reviewer-tools.txt` records installed versions. Semgrep metrics and version checks are off; its two locally authored rules live under `/opt/hermes-reviewer/rules/`. Use that explicit rules file, `--metrics off --disable-version-check`, and the explicit baked Ruff/yamllint configs. Never use target-controlled configs, Semgrep registry/auto rules, autofix or target builds. Static tools provide limited checks; missing coverage belongs in the report's `Tooling gaps:` line, not an ad hoc package install.

Renovate groups the uv version and digest, native versions/checksums, the four direct Python tools and workflow actions as `security-reviewer image inputs`.
It proposes the `nousresearch/hermes-sandbox` base version and digest separately, so an interpreter change cannot block routine tool updates; that pull request passes the same automerge gate.
Its pep621 manager regenerates `uv.lock`, and scoped lockfile maintenance refreshes transitive dependencies through the resolver.
Routine updates require seven-day-old source timestamps, with two exceptions: lockfile maintenance and GitHub Actions digest updates can proceed without a timestamp.
When a timestamp is available, the seven-day wait still applies; uv also enforces its cooldown during lock refreshes.
A mutable `desktop` tag cannot prove a release is old enough; default Docker versioning follows the versioned `-desktop` suffix instead.
Missing timestamps on other updates, checksum failures and an inconsistent dependency lock stop the update.
The cooldown deliberately delays fixes by seven days.
Image-input automerge is enabled; Renovate merges after the stability check and all image checks pass.
The operator-visible settings step adds `sandbox-changes` and `sandbox-build` to the existing master ruleset without removing other checks.
Required checks must have a workflow on master before they are added.
Without a bypass actor, adding them earlier blocks other PRs.

The manual bootstrap and exceptional delivery procedure is below. Routine Renovate image updates use the same checksum, cooldown, non-root fixture and signed-digest promotion gates in CI; they do not require repeating the manual VM candidate gate. The profile now tracks `stable`; the existing weekly refresh pulls that configured tag and replaces only idle stale-image containers. Promotion changes the tag, not an already-running container.

1. Change image inputs on an isolated branch, rebase onto freshly fetched master, and open a PR.
2. Read all PR checks: `changes`/`lint`/`build`, `ente-changes`/`ente-build` and `sandbox-changes`/`sandbox-build`. The build tests all seven positive fixtures and clean controls as UID/GID 1000 through `bash -lc` with a temporary writable HOME. An altered-checksum build must fail before archive extraction.
3. Resolve `sha-<PR head SHA first 12 characters>` once to its registry digest.
4. Verify that digest with Cosign, GitHub issuer `https://token.actions.githubusercontent.com`, and certificate identity `https://github.com/mnbf9rca/kubernetes_config/.github/workflows/hermes-security-reviewer-image.yml@refs/pull/<PR>/merge`.
5. Confirm the operator's GHCR publication/pull authorization; do not add VM registry credentials or change package visibility implicitly.
6. Pull that exact digest on the VM and run the disposable candidate without profile, workspace or Docker-socket mounts:

   ```sh
   docker run --rm --user 1000:1000 --entrypoint /bin/sh "$IMAGE" \
     -c 'tooling_home=$(mktemp -d /tmp/hermes-reviewer.XXXXXX); export HOME="$tooling_home"; exec bash -lc /opt/hermes-reviewer/test-tools.sh'
   ```

7. Obtain the independent review and report the candidate deployed with its PR number; the chief of staff merges once every required check has passed.
8. Check `sandbox-promote` succeeded and registry `stable` equals the verified digest. The merge job resolves the PR tag once, verifies the anchored PR signature, then retags that same digest; it never rebuilds. Fork builds cannot push/sign and must be reopened on a repository branch before merge.

The installed weekly refresh derives each profile's backend/image from `build_profile_terminal_scope` through the current PM runtime with lazy installs disabled. It pulls desktop and the reviewer's configured stable tag once each; it never promotes or rewrites a profile ref. Both idle checks still protect stale-container removal. Worker-only status with an unknown gateway state is conservatively kept.

For an urgent reviewer image rollback, run `/home/hermes/.local/bin/hermes -p security_reviewer config set terminal.docker_image nousresearch/hermes-sandbox:desktop`.
Then run the setup helper `security_reviewer --policy-only` to mirror the image into `.env`.
The image leaf is no longer managed, so the native writer can select it; the helper preserves the selected image.
Pull that image, recreate only proven idle reviewer containers, and record missing scanner coverage.
Do not change registry stable or managed scope to roll back one profile.

### Security reviewer operation

Before admitting review work after a rebuild or update, verify the isolation boundary in a real worker.

- Disable messaging and API adapters, external memory and 1Password. Require an empty `mcp_servers` map.
- Limit the CLI and worker to `web`, `file`, `terminal`, `skills` and `kanban` plus `reviewer_tooling_request`. Exclude Home Assistant, mail, MCP, cron tools and host-shell access.
- Treat targets as untrusted data. Require static inspection only. Never run target scripts, tests, hooks or builds, install dependencies, apply automatic fixes or publish results.
- Tool requests must remain blocked and unassigned for the operator. The request tool deliberately bypasses dispatcher assignment so a request cannot dispatch work.

`R` below means `/home/hermes/.hermes/profiles/security_reviewer`. Check the selected provider and model in the profile before troubleshooting an authentication failure.

File tickets on explicit board `security_reviewer`, assigned to `security_reviewer`, with absolute input paths, snapshot and scope. Ordinary tickets inherit its model; do not set provider/model overrides. Native board creation leaves the global current-board pointer unchanged. The board is routing, not an ACL. The operator accepted ordinary `kanban_create` authority, including its ability to dispatch another profile with a reviewer-written body; the persona forbids doing so. This is not a review gate on HAL or another agent.

Allow only approved read-only inputs, at identical absolute paths. Keep report output in the reviewer’s writable workspace. Exclude profile homes, board databases, shared attachments, writable host scripts and the Docker socket. Read-only mounts do not prevent network disclosure.

For authorized requesters check for this read-only report bind in both saved YAML and the environment fallback.

```text
/home/hermes/.hermes/profiles/security_reviewer/workspace:/home/hermes/.hermes/profiles/security_reviewer/workspace:ro
```

Preserve unrelated binds. Exclude the quarantined reader from requester and report mounts.

Require a report path, verdict, input revision, evidence and tooling gaps on completion. A missing check is unassessed. Repeat gaps in the task summary.

Check `hermes kanban --board security_reviewer list` for tooling requests. Require a matching live worker claim, a finalized report and a self-contained reason. Keep `kanban.default_assignee` unset. Only the operator may install tools or close requests.

An open tooling request does not retain its linked completed review report. Put a self-contained check/reason in the card. A done, non-archived request absorbs later requests for that tool; archive it to allow a new request. Neither limit makes a missing check assessed.

Review third-party skills before activation. Preserve provenance and licensing. Persona guidance does not enforce tool restrictions.

For report cleanup check the profile schedule and its selected script before running a dry run. Only final reports older than 30 days for completed or archived tasks are eligible. Preserve unknown, open, symlink and error cases. Never grant the sandbox a writable host script mount. Use the example only if the live command supports it.

```sh
/usr/bin/python3 /home/hermes/.hermes/profiles/security_reviewer/scripts/security-reviewer-sweep.py --dry-run
/home/hermes/.local/bin/hermes -p security_reviewer cron list
```

Pause that job to roll back cleanup. The private deployment-time backup is for diagnosis only; do not restore requester `config.yaml` or `.env` over current files, because that would undo later unrelated changes, including the shared root configuration.

To remove report access for each authorized requester:

1. Delete only the exact reviewer-report entry above from saved YAML `terminal.docker_volumes`, preserving every other mount and setting.
2. Run `/home/hermes/.hermes/scripts/hermes-profile-docker-setup.sh <profile> --sync-mounts` for that requester, including `default`.
3. Check `build_profile_terminal_scope` and the profile environment for the remaining mounts and absence of the reviewer report bind.
4. Recreate only proven-idle containers whose mounts are stale.

For full removal:

1. Park ready reviewer tickets or remove its board from dispatch through the native board lifecycle.
2. Wait for running reviewer work to finish.
3. Pause the cleanup job identified by `hermes -p security_reviewer cron list`.
4. Disable the profile-local tooling-request plugin.
5. Preserve wanted reports, persona, configuration and enabled skills privately.
6. Remove report access with the four steps above.
7. Remove `security_reviewer` through upstream's profile-removal flow.
8. Archive the dedicated board, retaining task history.

Remove no input directory or other profile's state. Profile files, scripts and job store ride the existing nightly `~/.hermes` backup; no new unit or monitor was added, and the alive check watches the shared gateway and dashboard.
