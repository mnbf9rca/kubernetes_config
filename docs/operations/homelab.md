# Homelab cluster reference

Single-node Talos Linux VM on Proxmox (`pve3`), managed by Omni, serving the media / downloads stack and the health-data pipeline.
Private `*.cynexia.net` apps use Tailscale; selected `*.cynexia.com` origins use the shared Cloudflare tunnel.
Kubectl context: `cynexia-homelab`.

## Platform stack

| Component | Notes |
|---|---|
| Talos Linux | Single-node VM on Proxmox, managed by Omni (cluster name `homelab`) |
| Tailscale | Talos system extension on the host: subnet router + remote `talosctl`/`kubectl` |
| Traefik | hostNetwork DaemonSet on :80/:443. No MetalLB. |
| cert-manager | Let's Encrypt, Route53 DNS-01 solver, single wildcard `*.cynexia.net` cert |
| local-path-provisioner | Backed by the node's SSD user volume (`/var/mnt/ssd`) |
| NFS CSI driver | Static PV/PVCs against the Proxmox host's ZFS pool |
| keel | Floating image updates, including keel itself; see [keel](#keel) below |
| restic | Nightly CronJob (03:00 UTC) → Backblaze B2 `b2:homelab-restic-d5e15f22`, 7 daily / 4 weekly / 6 monthly. Pings healthchecks.io on start and exit code — see [monitoring.md](monitoring.md#the-restic-ping-wrapper) |
| jottacloud-backup | Synced area → encrypted NFS → Kopia/B2 `cloud-files-backup`; `jottacloud-backup` push monitor |
| jottacloud-archive | Archive area → separate encrypted NFS → Kopia/B2 `cloud-files-archive-backup`; verified backup and restore, with its own push monitor |

Workloads run on the single node because Omni's own system patch `400-homelab-control-planes-untaint` sets `cluster.allowSchedulingOnControlPlanes: true` — the mirror of the VPS twin described in [vps.md](vps.md), labelled `omni.sidero.dev/system-patch:`, so Omni owns it and it must never be copied into a file under `homelab/talos/`.

PSA: the cluster enforces `baseline` by default.
`traefik` (hostNetwork/hostPort), `backup` (hostPath), and `netalertx` (NET_ADMIN) are elevated to `privileged` by labels in `homelab/bootstrap/namespaces.yaml`; check that file for the current list.
Any new workload requiring capabilities beyond PSA baseline needs the same treatment.

`cert-manager` and `local-path-storage` namespaces are created by their upstream manifests, so they are deliberately absent from `namespaces.yaml` (kustomize rejects duplicates).
**Those three upstream bases stay unwatched, and the 2026-08-26 Renovate widening did not change that.**
`cert-manager`, `nfs-csi` and `local-path` are pulled in as raw GitHub URLs with the version in the *path*, which the `kustomize` manager does not parse; it reads `?ref=` and `images:` transformers, and this tree has neither.
That manager's only footprint in the repo is the VPS's `vps/bootstrap/local-path/kustomization.yaml`, which pins its base with `?ref=`.
Bumping a homelab base is still a hand edit of the URL.
Update these three bundles during the Kubernetes step of `/update-estate`.
`keel`'s namespace **is** declared there, because upstream keel moved to Helm-only distribution and `homelab/bootstrap/keel/keel.yaml` is hand-written.

### keel

The manifests select `ghcr.io/keel-hq/keel:latest` for self-updates and `library/traefik:v3` for Traefik.
Use Keel’s writeback spelling to prevent an apply from rolling an unchanged image; see [Operational gotchas](#operational-gotchas).
Both controllers carry the full keel annotation set: `force`, `match-tag: "true"`, `poll`, and `@every 6h`.
Every container moved to a floating image has `imagePullPolicy: Always`.
Jobs and CronJobs pull their floating tags at each run without keel annotations.

The accepted recovery point for application data is the nightly dump or application snapshot captured by restic.
An automatic update can require restoration and lose changes since that recovery point.
The existing restore procedures remain the recovery path.

`scripts/check-renovate-scope.py` checks floating controller annotations and Renovate coverage for remaining pins.
The `alpine/k8s` backup runtime stays pinned because it has no suitable floating tag.
Renovate excludes floating runtime images from digest pinning.

keel's RBAC was trimmed on both clusters on August 26, 2026 (PR #68): no `secrets` rule, no `pods/portforward`.
Verify keel's permissions with a SelfSubjectAccessReview issued with keel's own ServiceAccount token from inside the cluster — `kubectl auth can-i --as=` is meaningless through the Omni proxy, which ignores impersonation and answers as the caller.

## Namespaces and workloads

| Namespace | Purpose | Services |
|---|---|---|
| `downloads` | Media management | sonarr, radarr, sabnzbd, hydra2, emby |
| `ente-export` | Photo archive | Ente export to readable NFS and encrypted Kopia snapshots in B2 |
| `jottacloud-backup` | Cloud backup | Independent Synced and Archive CronJobs |
| `cert-manager` | TLS | cert-manager controller |
| `traefik` | Ingress | Traefik DaemonSet (PSA privileged — hostNetwork) |
| `keel` | Auto-updates | keel controller |
| `backup` | Backup | restic init Job + nightly CronJob (PSA privileged — hostPath), and the nightly `hermes-pull` CronJob |
| `health` | Personal health data pipeline | influxdb, apple-health-ingester, garmin-grafana, influxdb-mcp (behind Cloudflare Access), pdc-agent (the Grafana Cloud Private Datasource Connect tunnel), and the withings-ingest, cloudflare-analytics, backup and freshness CronJobs — see [homelab-health.md](homelab-health.md) |
| `hindsight` | Memory backend for the Hermes profiles | hindsight API, its PostgreSQL, the nightly `pg_dump` and the hourly canary — see [hindsight.md](hindsight.md) |
| `printing` | Core One+ printer services | Spoolman inventory, FilaBridge filament accounting, PrintGuard failure detection — see below |
| `cloudflared` | Shared homelab Cloudflare tunnel | Connector for health, Hermes, proxy and Homepage routes — `homelab/bootstrap/cloudflared/` |
| `homepage` | Service directory | Homepage at `home.cynexia.com` behind Cloudflare Access; current card count: `/api/services` |
| `netalertx` | Private device inventory | Merged OPNsense ARP and Netdisco access-port import, ICMP, NBTSCAN, INTRNT and daily NMAP; see [NetAlertX](#netalertx) |
| `netdisco` | Switch-port inventory | Netdisco web and backend, its PostgreSQL and the nightly `netdisco-pg-dump` CronJob; see [Netdisco](#netdisco) |
| `local-stt` | Local speech recognition | [Wyoming speech servers](#wyoming-speech-servers) for Home Assistant Assist |
| `ops` | Cluster-wide operational jobs | `update-watch` and `keel-fresh` CronJobs — see below |
| `proxy` | Residential egress for changedetection on the VPS | tinyproxy — see [vps.md](vps.md#residential-egress-through-the-homelab) |

Ingress hostnames are `*.cynexia.net` (Route53), Traefik-fronted, LAN/Tailscale only: `sonarr`, `radarr`, `sab`, `hydra`, `emby`, `hindsight`, `hindsight-ui`, `spoolman`, `filabridge`, `printguard`, `netalertx`, `netdisco`.
`grafana-health.cynexia.net` was one of them until September 6, 2026, when the self-hosted Grafana was removed.

Retired in the rebuild: immich, ollama, open-webui, komga, jellyfin, mylar3, lazylibrarian, caddy, postgresql.
tinyproxy was on that list until September 2, 2026, when it returned in its own `proxy` namespace to serve changedetection on the VPS — see [vps.md](vps.md#residential-egress-through-the-homelab).

### Wyoming speech servers

Use the [LAN address](#node-network) with TCP port 30300 for [faster-whisper](../../homelab/workloads/faster-whisper.yaml) or 30301 for [Parakeet](../../homelab/workloads/parakeet.yaml).
Wyoming carries unencrypted audio without authentication.
Restrict access to trusted networks and never forward these ports publicly.
The nftables proxy defaults NodePorts to the primary address, which is the storage NIC here.
Each Service routes only its port on the static LAN IP through `externalIPs`, preserving baseline pod security.
[This field is deprecated](https://kubernetes.io/blog/2026/05/14/kubernetes-v1-36-deprecation-and-removal-of-service-externalips/). Verify support before upgrading kube-proxy and migrate before it stops routing these ports.
There is no Ingress or tunnel route.

Both services use the [Open Home Foundation CPU image](https://github.com/OHF-Voice/wyoming-faster-whisper) with explicit English models.
Whisper uses small.en with int8 computation and greedy decoding. Parakeet uses the English TDT 0.6B v2 int8 graphs through sherpa-onnx.
The CPU caps match the inference threads. Four for Whisper and two for Parakeet keep the combined ceiling below eight vCPUs.
At each pod start the init container checks the model’s main revision on Hugging Face before serving audio.
It reuses unchanged weights on its own local-path claim.
Read the snapshot revision in the final path from `kubectl -n local-stt logs deploy/<name> -c model`.
The server uses only the cached model, disables Hub access and omits transcript text from normal logs.
Flannel does not enforce egress policies here. Recheck upstream networking when changing the server.
Use `kubectl -n local-stt get pods,svc,pvc` for endpoints and readiness.
For a startup failure inspect the model container first.
TCP readiness checks the Wyoming listener after model loading. It cannot prove recognition quality.

In Home Assistant, add a Wyoming Protocol integration per endpoint.
Both advertise `faster-whisper` as their program name. Identify them by host and port and label the Parakeet entry.
Select English (`en`) for recognition. Keep the preferred assistant’s conversation and speech output languages.
Duplicate the preferred Assist pipeline and change the copy’s speech recognition engine.
Keep any satellite assignment a separate operator decision.

To retire a server, first move any clients off its test pipeline.
Remove that pipeline and its Wyoming integration from Home Assistant.
Delete its workload file and entry in `homelab/workloads/kustomization.yaml`.
The apply workflow does not prune. Delete its Service and Deployment explicitly in `local-stt` on `cynexia-homelab`.
Check the claim and retained volume before discarding the model cache.
Remove the namespace declaration and live namespace only after both services are retired and the namespace is empty.

### Shared Cloudflare tunnel

cloudflared was retired from the downloads-era stack but remains in `homelab/bootstrap/cloudflared/` for the whole homelab.
The connector runs in the `cloudflared` namespace with tunnel UUID `1a4245a3-5264-420c-9893-b45ff25a0214`, separate from the VPS `cynexia-vps` tunnel.
Match the tunnel by UUID in Cloudflare. Renaming it does not rotate credentials.
The legacy 1Password **DOCUMENT** item `health-cloudflared` is retrieved by ID through `make create-homelab-cloudflared-secret` (`op document get`, not `op read`).
The tunnel serves origins in `health`, `proxy`, `homepage` and the Hermes VM.
After editing its ConfigMap routes, restart `deploy/cloudflared` in the `cloudflared` namespace because the config uses a `subPath` mount.

Public `*.cynexia.com` hostnames on this tunnel:

| Hostname | Purpose |
|---|---|
| `hae.cynexia.com` | Health Auto Export ingest → `apple-health-ingester` |
| `mcp.cynexia.com` | Claude/Hermes MCP connector, via Cloudflare Access (Managed OAuth) |
| `hermes.cynexia.com` | Hermes agent dashboard on the hermes VM (`hermes.cynexia.net:9119`, off-cluster), via Cloudflare Access (karakeep-style email policy) |
| `hermes-web.cynexia.com` | Hermes gateway Webapp on the same VM (`hermes.cynexia.net:9120`, off-cluster), through its own Access app `hermes-web` (email policy only) |
| `proxy.cynexia.com` | Residential egress proxy for changedetection on the VPS — see [vps.md](vps.md#residential-egress-through-the-homelab) |
| `home.cynexia.com` | Static service directory in the `homepage` namespace; Access app uses only `allow_cynexia_com` |

After changing hostnames in `homelab/bootstrap/cloudflared/cloudflared.yaml`, every hostname needs a proxied CNAME to `1a4245a3-5264-420c-9893-b45ff25a0214.cfargotunnel.com`.
`make route-homelab-dns` mints them all, but it shells out to `cloudflared tunnel route dns`, which needs an **origin certificate** at `~/.cloudflared/cert.pem`.
On a machine that has never run `cloudflared tunnel login` that file does not exist, the target aborts under `set -euo pipefail` on the *first* hostname, and a newly added one is never reached — `cloudflared` is not in `make check-tools`, so nothing warns first.
Either run `cloudflared tunnel login` once, or create the single record through the Cloudflare API (zone `2bf4553c3f994e36202b5f574577d2e5`), which is also the only way to set the record comment this zone uses as its provenance note.

To recreate the credentials Secret, `make create-homelab-cloudflared-secret`.

`homelab/workloads/homepage.yaml` serves a grouped directory at `home.cynexia.com`, including local device interfaces and cloud consoles. Read its live `/api/services` response for the current card count.
Its origin has no login, so the Cloudflare Access application for that hostname, with only the reusable `allow_cynexia_com` policy, is the public gate.
Deleting that application exposes the page.
The Buddy3D camera card opens `rtsp://192.168.17.103/live` in a registered RTSP player; browsers do not render that stream themselves.
Local IP links need LAN or tailnet reachability from the browser.
Later edits to the ConfigMap need `kubectl -n homepage rollout restart deploy/homepage` because its files use `subPath` mounts.

### NetAlertX

`https://netalertx.cynexia.net` is a private Traefik UI.
Its Route53 `A` record in zone `Z3409TNW35PGSS` points to `10.100.0.100` with TTL 60 (see [DNS](#dns-route53)).
Keep it off the public Cloudflare tunnel.
The operator chose no UI password. Anyone on the private LAN or tailnet who can reach the UI can change its settings, so do not expose the Ingress publicly.
Manual device labels, locks, groups and network-tree assignments live on `netalertx-data` and survive pod restarts.
Device types use exactly ten values.
Gateway covers the OPNsense interfaces and the ISP router, and Switch and AP are as named.
Server covers hypervisors, VMs, the Talos node, Raspberry Pis running a service, iLO and JetKVM.
Computer is a desktop or laptop, and Mobile covers phones, tablets and watches.
Media covers speakers, receivers, consoles and streamers, and Camera covers cameras and doorbells.
Printer is as named, and IoT covers sensors, plugs, hubs, meters, appliances, the UPS and the scales.
The type field is free text and the filter dropdown lists every value in use, so a new device typed with any other word lengthens the dropdown.
New devices arrive with a blank type, so type them by hand.
The network tree accepts only parents whose type is in `NETWORK_DEVICE_TYPES`, and that list does not include Server.
To hang VMs under their host, add Server to `NETWORK_DEVICE_TYPES` through the override.

`homelab/workloads/scripts/netalertx-bootstrap.sh` owns one no-auth REST Import from the in-cluster Netdisco exporter, five-minute REST/ICMP schedules, three scan subnets, 90-day device history, `LOG_LEVEL=minimal`, the device-table columns and filters (`UI_device_columns`, `UI_columns_filters`), the default view (`UI_MY_DEVICES`) and the ignored pod network (`NEWDEV_ignored_IPs`) through `APP_CONF_OVERRIDE`; `LOADED_PLUGINS` includes REST Import, ICMP, NBTSCAN, INTRNT and NMAP.
Do not edit those settings in the UI: the next start reapplies them.
The override explicitly schedules NBTSCAN, INTRNT and daily 02:00 NMAP in NetAlertX's configured timezone (Europe/London on 2026-10-09), and disables ARPSCAN, AVAHISCAN, DIGSCAN and NSLOOKUP; `LOADED_PLUGINS` alone does not stop an upstream plugin whose `*_RUN` default is active.
NBTSCAN looks for NetBIOS names, while INTRNT tracks WAN reachability; neither supplies a LAN MAC inventory.
NMAP uses the image default ports 1–10,000; the gateway will log this traffic and IoT devices may react badly, so exclude a sensitive device by appending `--exclude <device IP>` to `NMAP_ARGS` in Settings (keep the default `-p -10000`).
The first 96-device pass took 24 minutes; NetAlertX runs plugins serially, so REST and ICMP cycles wait during NMAP.
The exporter fetches OPNsense's resolved ARP snapshot (`mac`, `ip`, `hostname`, `manufacturer`) through `search_arp?resolve=yes` and merges Netdisco's active access-port MACs into one JSON array.
Every gateway row remains separate, even when the same MAC appears on several interfaces; matching rows all gain the Netdisco switch MAC and port without replacing their gateway IP or interface name.
A Netdisco-only MAC is imported with its latest active Netdisco IP, or no IP if none is known, plus its switch and port.
It also maps the row's `intf_description` (the OPNsense interface name, such as LAN, iot, servers, WAN or LAN3backupport) to the device VLAN field.
The exporter's raw `netdisco_vlan` stays in the JSON for inspection; it is not mapped to NetAlertX's VLAN field.
Filter the device table by network name with the VLAN filter dropdown (`UI_columns_filters`) or the search box; the VLAN column only sorts.
The override shows these device-table columns through `UI_device_columns`: icon, name, type, MAC vendor, first seen, last seen, last IP, VLAN, status, full MAC, source plugin and custom properties.
The default device view excludes archived devices; the Archived tile still shows them.
A device seen only by ICMP, with no ARP row, has no VLAN.
The gateway's single MAC appears on several VLANs, so NetAlertX may show any one of those interface names for that device.
`NEWDEV_ignored_IPs` holds the SQL `LIKE` pattern `10.244.%` so the pod's own address in the Kubernetes pod network creates no device row after each restart.
Dnsmasq serves DHCPv4 names, and Unbound forwards `lan.cynexia.net` and reverse lookups to it, so active ARP rows with PTR records carry hostnames across all three VLANs.
The ARP-only OPNsense key and secret still come from `op://Homelab/netalertx/opnsense-key` and `/opnsense-secret`; they now enter the `netdisco` Secret and exporter container, not NetAlertX's configuration.
Its OPNsense user has only `Diagnostics: ARP Table`.
Keep the Netdisco Secret and pod environment private; older `netalertx-data` backups can still contain the previous import's encoded credentials.

ICMP sweeps Home (`192.168.17.0/24`), Servers (`10.100.0.0/24`) and IoT (`10.0.2.0/24`) every five minutes.
The three `/24` sweeps exceeded the image's 10-second default timeout, so the override bounds each ICMP run at 120 seconds, below the five-minute schedule.
The pod uses routed pings, not layer-2 discovery on each VLAN.
The exporter uses the gateway ARP snapshot, which is cached for 30 seconds, and Netdisco's access-port view, which refreshes through five-minute `macwalk` runs.
If the Netdisco query fails, the import still returns gateway rows without parent enrichment; if the gateway call fails, it returns 503 with no partial inventory.
During a Netdisco pod restart the whole REST feed is unavailable until the pod returns. ICMP continues checking known IPs, but MAC-only devices may briefly show Down or Disconnected.
The gateway retains an ARP entry for about 20 minutes after contact (`net.link.ether.inet.max_age=1200` on 2026-10-09), so a departed device can linger in the import for that long.
Check the Dnsmasq lease duration before treating a DNS name as evidence that a client is still present.
An access-port row asserts presence until Netdisco marks it inactive on a later macsuck, so a departed device's Down alert can lag switch MAC aging plus a five-minute collection interval and the five-minute import interval.
ICMP-silent devices may be slow to change presence state.
The gateway mDNS repeater is enabled on all three VLANs, but the image's Avahi lookup resolved zero names from a normal pod; `AVAHISCAN` stays off.
Add or lock names manually for static-address devices.
MAC is the identity key: randomized MACs create new records, and several IPs sharing one MAC can collapse into one device.
The network tree receives parent switch and port from Netdisco for active access-port MACs; device types and other parent assignments remain manual.

The existing nightly restic job backs up the entire `netalertx-data` local-path PVC and checks for `/data/db/app.db`.
To restore, stop the Deployment, restore the whole PVC directory including any `app.db-wal` and `app.db-shm`, restart, and check the UI and database.
A live-file restic copy can capture inconsistent SQLite state despite a passing file-size gate; use a different snapshot if SQLite will not open.
No separate backup Job or freshness check exists for this mostly idle database.

### Netdisco

`https://netdisco.cynexia.net` is a private Traefik route to the login-protected Netdisco UI. Its Homepage card is under Network. Search by device name, IP or MAC for the learned switch port; movement history appears after a later natural change. Netdisco polls six switches (`192.168.17.10`–`.14`, `.72`) and the OPNsense Servers address `10.100.0.1` only.

The two read-only SNMP communities are scoped per address in the Secret-backed `deployment.yml`; there is no write community. A separate ARP-only OPNsense API key and secret in the same Kubernetes Secret feed the exporter on port 5001, reached through the in-cluster Service. The Ingress still points at the UI on port 5000. The first admin was created interactively; its login is at `op://Homelab/netdisco/admin-username` and `/admin-password`.

After a `deployment.yml` Secret change, restart the Deployment with `kubectl --context cynexia-homelab -n netdisco rollout restart deploy/netdisco`: its `subPath` mount does not update in place.

`schedule.macwalk.when` in that Secret is `*/5 * * * *`, replacing the packaged default of minute 20 each hour. A macwalk queues collection of access-port locations; a device that leaves can remain present until the switch ages its MAC and the next collection and NetAlertX import run. This interval is an inventory cadence, not an instantaneous reachability signal.

OPNsense has `os-net-snmp` enabled on `10.100.0.1:161` with `l3visibility=1` (`sysServices=76`). It is not listening on Home `192.168.17.1`; the Servers policy already allows the Talos node through. The gateway's ARP table supplies IP-to-MAC mapping across Home, Servers and IoT. Dnsmasq/Unbound PTR records supply names when present. An ARP entry, name or move can lag the live link until the next Netdisco collection; do not use it as an instantaneous reachability test. To roll gateway SNMP back, disable Net-SNMP in Services or remove `os-net-snmp`; retain the saved gateway config `config-1791562068.9104.xml`.

Netdisco records four manual links. Gateway `ix0` and `ix1` connect to CRS309 `opnsense (5)` and `opnsense (6)`, respectively. CRS309 `Study` connects to Study `Uplink`, and CRS309 `loft` connects to Loft `SFP+2`.

The CRS309 `POE` port connects to a Zyxel XMG-108HP under the stairs. This PoE++ switch has eight 2.5 GbE ports, one 10G SFP+ port and no management address for Netdisco to poll. Because the switch is unmanaged, it cannot enforce a filter rule. The Zyxel also passes tagged traffic unchanged. Home Assistant (`192.168.17.102`) reached the IoT network on VLAN 3000 through it.

The `under-stairs` AP22 (`192.168.17.209`) and `first-floor` (`192.168.17.199`) are the two HPE Instant On access points connected to the Zyxel. The third access point, `garage` (`192.168.17.66`), plugs into the garage GS1900 on `GigabitEthernet4`. A Mac plugged into the Zyxel received the `under-stairs` LLDP announcement unchanged.

Netdisco reports `first-floor` (`192.168.17.199`) as the neighbour on the lounge GS1900 uplink, `GigabitEthernet1`. The lounge uplink likely connects to the Zyxel and receives the forwarded `first-floor` LLDP announcement there. The cable has yet to be traced. Do not add a manual CRS309-to-lounge link or a pseudo-device in Netdisco.

The CRS309 learns downstream MAC addresses behind `POE`. The Secret-backed `deployment.yml` sets `macsuck_no_deviceports` for that port alone so upstream MAC rows cannot displace polled edge locations. Netdisco shows no switch port for devices connected directly to the Zyxel or for Wi-Fi clients of either access point on the Zyxel. It still locates devices on the polled lounge GS1900 at their individual ports. Discovery resets the `is_uplink` database flag on CRS309 `POE`. The MAC exclusion persists across discovery.

Avoid `expire-nodes -d 192.168.17.11 -p POE` for stale uplink rows. It also archives valid edge rows that share those MAC addresses. Devices behind unpolled access points appear at the nearest polled uplink.

Look up device ports in Netdisco. Confirm LAG member pairings on the switches before adding links. SwOS does not expose LLDP or reliably map LAG bridge-port IDs to ifIndex, so bonded-host ports may be absent.

PostgreSQL 18 stores data under `/var/lib/postgresql/18/docker` on `netdisco-postgres-data`. The `netdisco-pg-dump` CronJob writes an atomic gzip SQL dump to `netdisco-dumps` at 02:25Z, keeps seven files, and pushes to its [Kuma push monitor](uptime-kuma.md#monitor-list). The 03:00 restic sweep copies that PVC; its expected/fresh gate requires ≥360,000 B and <30h. To restore, recover one `netdisco-*.sql.gz` from a restic snapshot to the workstation. In a shell with `set -o pipefail`, run `gzip -dc <dump> | kubectl --context cynexia-homelab -n netdisco exec -i deployment/netdisco -c postgres -- psql -v ON_ERROR_STOP=1 -U netdisco -d netdisco`. The in-pod socket authenticates locally without printing a password. Then `kubectl --context cynexia-homelab -n netdisco rollout restart deployment/netdisco` and verify the login and device count. The dump uses `--clean --if-exists`, so it replaces database objects.

### The `ops` namespace

`homelab/ops/` holds work that belongs to the estate rather than to any one application: two CronJobs, both dead-man's-switches over the update path itself.

- **`update-watch`**, at 06:45Z daily, reads the Renovate dependency dashboard through GitHub's unauthenticated API.
  It pushes DOWN for dependency lookup failures or a missing dashboard, and UP when neither condition exists.
  It does not track pull-request age or dashboard age.
  It pushes **nothing at all** on a run that could not read GitHub, which stops "I could not look" reading as "everything is fine".
  Full behaviour and every cause of DOWN: [monitoring.md](monitoring.md#the-update-watcher).
- **`keel-fresh`**, at 07:15Z daily, makes one request to keel's own `/metrics` — a single ClusterIP endpoint, `keel.keel.svc.cluster.local:9300`, reached across the namespace boundary from `ops`; it scrapes nothing else and holds no cluster-wide read — and pushes the `homelab-keel-fresh` uptime-kuma monitor.
  It is the only thing that would notice keel's registry poll loop had wedged: keel's own probes hit `/healthz`, which stays green while the poll goroutine is dead.
  The configured `IMAGE_FLOOR` is 25, derived from the rendered floating controller images.
  Verdict enum and why there is no `/start`: [monitoring.md](monitoring.md#the-keel-dead-mans-switch).

The half-hour gap is deliberate: the two update-path checks should not alert in the same minute.
`keel-fresh` keeps two integers of state on a 32Mi `local-path` PVC, `keel-fresh-state` — the previous run's process start time and poll counter — which is the only way to assert a counter is *increasing*.
Its only peers are a ClusterIP in the `keel` namespace and `uptime.cynexia.com`.

Three things about this namespace are deliberate and should survive a refactor:

- **It is not `health` and not `backup`.**
  Its scope is the whole repo, so a health-namespace object alerting about other namespaces would misstate ownership; and `backup` runs at PSA privileged for restic's hostPaths, which an outbound-HTTPS poller has no business inheriting.
  `ops` is PSA baseline, the cluster default, and needs no ServiceAccount and no RBAC.
- **Each scheduled run pulls its runtime image.**
  The manifests select `python:3-alpine` for `update-watch` and `curlimages/curl:latest` for `keel-fresh`.
  Both use `imagePullPolicy: Always` and no keel annotations.
- **Removal is one commit,** with a long list in it.
  Drop `- ops` from `homelab/kustomization.yaml`, `rm -r homelab/ops/`, remove the namespace block, remove every `OPS_*` variable from `.env.tpl` and from both Makefile lists — `OPS_KUMA_UPDATE_TOKEN` and `OPS_KUMA_KEEL_TOKEN`, plus `OPS_HC_UPDATE_UUID` for as long as that retired line is still wired; grep rather than working from a list here — and from `scripts/check-ping-bodies.py` remove **both** `REQUIRED_TARGETS` entries (`update-watch.py` and `keel-fresh.sh`), **every name in that file's `update-watch.py` block of `PY_VALUE_ALLOWLIST`** — no count is written here, because it read "eight" while the block held nine, and a stale count leaves names on a security allowlist for code that no longer exists — and `PUSH_URL` from `DENY_VARS`.
  Then apply, `kubectl delete namespace ops` — which takes the `keel-fresh-state` PVC with it — and delete the `keel` **Service** in the `keel` namespace, which exists only to serve `keel-fresh` and survives deletion of the `ops` namespace.
  Retire the update watcher and Keel freshness monitors in Kuma, then delete their 1Password items.

  Removing only `keel-fresh` and keeping `update-watch` is the same list minus the `OPS_KUMA_UPDATE_TOKEN`, `update-watch.py` and `PY_VALUE_ALLOWLIST` items, and without deleting the namespace.

### Printing

The three private UIs are `https://spoolman.cynexia.net`, `https://filabridge.cynexia.net`, and `https://printguard.cynexia.net`. They have no login. Treat LAN/tailnet access as full control. Do not publish them to the internet. PrintGuard must be running and watching the print to detect or report a failure. Check its dashboard before relying on it.

The Core One+ PrusaLink address is `192.168.17.97`. The separate Buddy3D camera has Local Stream Mode enabled at `rtsp://192.168.17.103/live`. FilaBridge reaches Spoolman at `http://spoolman.printing.svc.cluster.local:8000`. The Telegram bot token is `op://Homelab/printguard/telegram_token`; the chat ID is its `chat_id` text field at `op://Homelab/printguard/chat_id`. Find the PrusaLink API key on the printer at **Settings > Network > PrusaLink**. It is the displayed password. Keep these values out of Git and terminal output.

First-run setup belongs to the operator:

1. Open Spoolman. Add the filament and the spool in the printer. Note its starting weight.
2. Open FilaBridge. Set the printer address to `192.168.17.97`. Read the PrusaLink API key from the printer screen and enter it. Set Spoolman to `http://spoolman.printing.svc.cluster.local:8000`. Map the Core One+ toolhead to the loaded spool.
3. Open PrintGuard. Add the printer at `192.168.17.97` with user `maker` and the API key as its password. Add the RTSP camera. Link a monitor to the printer and camera.
4. Open the monitor tile and find **On sustained defect** under **Monitoring**. Set it to **Pause the print**. Turn **Push notifications** on. Keep the initial threshold at 0.75 and three consecutive detections. Crop the print area into the square detection region.
5. Enter the Telegram bot token and chat ID from 1Password. Send a test alert. Confirm its snapshot arrives.

For acceptance, start a small print through Prusa Connect. After it finishes, compare FilaBridge's recorded use with the decrease in Spoolman's mapped spool weight. During a separate safe Prusa Connect print, stage a visible failure while present at the printer. Confirm the printer pauses after a sustained detection. Confirm Telegram receives a snapshot with the pause result. Stop the test if needed.

Spoolman stores `spoolman.db` on `spoolman-data`, FilaBridge stores `filabridge.db` on `filabridge-data`, and PrintGuard stores `state.json` on `printguard-data`. The existing nightly homelab restic job copies these local-path PVCs. If state is lost, restore the whole matching PVC directory from restic, then restart that single Deployment. For FilaBridge, include `filabridge.db-wal` and `filabridge.db-shm`; do not restore `filabridge.db` alone. Restic copies live SQLite files, so a snapshot taken during a write can be inconsistent even when its file-size gate passes. After a restore, read the PrusaLink API key from the printer screen again. If PrintGuard needs its Telegram settings, re-enter them from 1Password.

## Storage and NFS

`10.10.10.1` is pve3's `vmbr100` address; pve3 owns the `tank` zpool and exports its folders over NFS as static PV/PVCs.
`fs.cynexia.net` resolves to the second Proxmox host `fs` at `10.100.0.8`, which has no zpool but powers the pool's drives: read [Proxmox hosts and pool drive power](#proxmox-hosts-and-pool-drive-power) before shutting down either host.

| Address | Typical paths |
|---|---|
| `10.10.10.1` (pve3) | `/tank/video/` (emby + *arr media), `/tank/appdata/*`, `/tank/largeappdata/*`; Jottacloud uses the sibling `jottacloud` and `jottacloud-archive` directories |

All the data that matters lives on that zpool.
The Talos node's own SSD partitions (vmdata LVM, user volume) are for VM/system lifecycle — etcd and local-path PVCs — not for NFS-backed data.
The homelab restic/B2 job backs up **only** that SSD (`/var/mnt/ssd/local-path-provisioner`); it does **not** cover the NFS zpool.
Of the NFS data, this repo backs up only the two Jottacloud staging trees, through Kopia to their own B2 repositories (see [Jottacloud backup and restore](#jottacloud-backup-and-restore)); the rest has its own backup story on the NAS side, outside this repo.

The restic backup CronJob and init Job select `restic/restic:latest` with `imagePullPolicy: Always`.
The Hermes pull CronJob selects `kroniak/ssh-client:latest` with the same pull policy.

Applications' own scheduled backups (sonarr, radarr, emby, sabnzbd) must write zips to `/config/Backups/` so restic catches them.
The sqlite-quiesce sidecar pattern from earlier drafts of the plan is **not** used here — it is redundant when the app's own zip backup already handles DB consistency.
(Both restic jobs carry a backup verification gate, in different shapes: the VPS gate checks its quiesce sidecars' snapshots, while the homelab gate checks mount identity, tree scale, an expected-artifact list and the freshness of the influx dumps and the hermes zip — see [monitoring.md](monitoring.md#the-backup-verification-gates).)

Until 2026-08 neither restic CronJob reported anywhere and neither had a runtime ceiling, so a hung run would have blocked every following night silently and been discovered at restore time.
Both now ping healthchecks.io — after the 2026-08-26 migration they are the only jobs in either cluster that still do — and carry `activeDeadlineSeconds` — [monitoring.md](monitoring.md#scheduled-work).

### Proxmox hosts and pool drive power

Two hosts form one Proxmox cluster.

| Host | Hardware | Role |
|---|---|---|
| `pve3.cynexia.net` | Dell OptiPlex 7080 Micro, Intel Core i5-10500T | Runs every virtual machine and owns the ZFS pool `tank` |
| `fs.cynexia.net` | HP ProLiant MicroServer Gen8, Intel Xeon E3-1260L, 16 GB RAM, no AVX2 | Runs no virtual machines and has no pool |

The pool's three drives sit in the HP MicroServer's drive bays.
Their data cables run to a 4-port SATA adapter (ASM1064) in the Dell, so only pve3 sees them.
The bays take their power from the HP's power supply, which runs only while the HP's motherboard is switched on.
That power dependency is the operator's understanding of the wiring, stated 2026-12-21; nobody has yet confirmed it with the case open.

**Hazard: if the HP shuts down or loses power while pve3 is running, pve3 loses all three pool drives at once, and the pool stops until they return.**
Every NFS-backed workload stops with it.

- **Shutting down:** shut down pve3 first and the HP second.
- **Powering on:** power on the HP first and pve3 second.
- **Swapping a drive:** the bays are not hot-plug, so shut down both machines first.

Look up live state instead of trusting a recorded value:

- Pool and drive state: `ssh root@pve3.cynexia.net zpool status tank`
- Proxmox cluster membership: `ssh root@pve3.cynexia.net pvecm nodes`

## Ente export and restore

The `ente-export` CronJob starts at 05:15 UTC. Its init container exports the full accessible Photos library, including shared and hidden albums. Its main container mounts the result read-only and backs up the whole tree, including local Trash and sidecars.
The operator accepts readable photos on the unencrypted pool. Both Jottacloud staging trees contain ciphertext.

Use only `10.10.10.1:/tank/largeappdata/ente-photos` at `/pool`. Leave the older sibling `ente` alone.
On pve3 check `zfs list -p -o name,avail,used,refer,quota,refquota tank/largeappdata/ente-photos` and `exportfs -v`.
Require the child export on the storage subnet, UID and GID 1999, mode 0700 and the file `/pool/.ente-export` containing `ente-export`. Never create the marker to work around a failed mount.
Set both ZFS quota and refquota to `5T` (5 TiB, 5,497,558,138,880 bytes each). Keep the static NFS volume and claim at their matching nominal capacity. ZFS enforces the limit. Verify it with `df -k /pool` in the Pod. Multiple album memberships generate separate copies by default, so Ente account usage understates export space. Leave 10% of usable pool capacity free. Stop before either limit and get approval before raising it.
Keep `/pool/photos` stable. Ente keys sync state by destination path. Album renames and membership changes follow Ente. Removed copies accumulate in local Trash without automatic pruning.

The private SSD claims separate CLI state from Kopia configuration and cache. Keep the vault key in `op://Homelab/ente-export/ENTE_CLI_VAULT_KEY` separate from the encrypted session and account keys in `/state/vault.json`.
Pod creation, exec or combined access to state and Secrets can unlock the account. Protect Kopia configuration and encrypted restic restores as credentials because S3 keys can persist even with repository password persistence off.
On HTTP 401, revocation or session expiry after 365 days of inactivity, use [operator login](apply-workflow.md#ente-login). After state loss restore matching state or sign in afresh and plan an explicit one-time `--adopt` reconnect before writing the existing tree.

### Bootstrap and recovery

1. Suspend the CronJob and check `kubectl -n ente-export get cronjob,jobs,pods,pvc`. Suspension leaves running Jobs alone. Forbid covers scheduled overlap only. Run one writer at a time and keep manual Jobs and login mutually exclusive.
2. Use the separate private B2 bucket in `Homelab/ente-export`. Initialize Kopia only in a verified empty bucket. Never recreate after a connection error. Check `kopia maintenance info` for owner `backup@ente-export` and `kopia policy show --global` for seven daily, four weekly and six monthly snapshots, zero hourly, annual and latest, and identical snapshots enabled. B2 keeps the latest version and deletes hidden versions after one day.
3. After login generate a manual Job using `kubectl -n ente-export create job ente-seed --from=cronjob/ente-export --dry-run=client -o json`. Set `.spec.activeDeadlineSeconds` to 604800 before creation. Keep the one-day TTL and set [Kuma timing](uptime-kuma.md#ente-export) before starting. Watch pool headroom, both SSD filesystems, copy counts and throughput. Investigate incomplete counts or unexpected growth before resuming. After a quota failure keep the state and export path. Resolve capacity first. A rerun verifies completed copies and retries missing data. An incomplete export blocks the backup.
4. Require a complete export, manifest, matching fresh snapshot from `backup@ente-export:/pool/photos`, zero errors including ignored errors, successful verification and full maintenance. Use `kopia snapshot list /pool/photos --show-identical` in the backup context to distinguish unchanged runs.
5. In an isolated helper connect read-only to the same repository, mount the source read-only and restore a nonempty photo and video from the accepted snapshot into private scratch with `kopia snapshot restore <root-object>/<relative-path> <destination>`. Use the accepted snapshot’s `rootEntry.obj` from `kopia snapshot list --json --show-identical` as the root object. Compare both against the originals with `cmp -s`. Keep paths private, disconnect and remove scratch.
6. Run one ordinary six-hour incremental Job while suspended to prove reconnect and reuse. Confirm the new snapshot and heartbeat. Restore normal monitor timing and enable scheduling only outside the one-hour catch-up window after acceptance.

## Jottacloud backup and restore

The existing Synced job continues unchanged.
Both jobs use `ghcr.io/mnbf9rca/jottacloud-backup:latest`, with independent data and config PVCs in `jottacloud-backup`.

| Area | CronJob | Remote and local source | NFS directory on pve3 | B2 repository |
|---|---|---|---|---|
| Synced | `jottacloud-backup-scheduled` | `jotta:` (`Sync`), `/data/jotta` | `/tank/largeappdata/jottacloud` | `cloud-files-backup` |
| Archive | `jottacloud-archive-scheduled` | `jotta-archive:` (`Jotta/Archive`), `/data/archive` | `/tank/largeappdata/jottacloud-archive` | `cloud-files-archive-backup` |

The Archive directory is owned by 1999:1999 with mode 0750 and uses the existing `/tank/largeappdata` export.
Its 2Ti PV capacity is a declaration, not a reservation or quota; check pool headroom before a large download.
Synced runs at 00:45, 06:45, 12:45 and 18:45 UTC; Archive runs at 03:45, 09:45, 15:45 and 21:45 UTC.
Normal runs start three hours after Synced; unusually long runs can overlap.
For a bootstrap, allow four times the projected download duration plus six hours for upload and housekeeping. Run outside a schedule tick with the CronJob suspended. The six-hour scheduled deadline comes from doubling the bootstrap duration and rounding up.
Both manual and scheduled Jobs have a one-day TTL.

Archive has its own bucket-scoped B2 key, Kopia password and maintenance identity, `backup@jotta-archive-backup-client`.
The image runs full Kopia maintenance after each snapshot, and its exclusion lock is local to the config PVC.
Separate repositories keep concurrent maintenance from touching the other area's history.

### Credentials and recovery

Archive credentials live at `op://Homelab/jottacloud-archive`: `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `KOPIA_PASSWORD`, `JOTTA_CRYPT_PASSWORD`, `RCLONE_CONFIG` and `kuma-push-token`.
The two passwords are concealed; the config uses the approved STRING exception described under [encryption at rest](#encryption-at-rest).
All Homelab vault writes use the operator's 1Password session; the service account reads and verifies values afterward.

1. Generate a fresh personal login token in Jottacloud's security settings when a new Archive login is needed.
2. Exchange it with standard authentication for a separate `jotta-archive` remote using device `Jotta` and mountpoint `Archive`.
3. Keep the token out of argv and history.
   Send it through hidden stdin.
   Suppress the final config display.
4. Measure Archive with that same temporary config before importing its current contents into the vault.
5. Save the measurement before the import.
   Verify the stored config through service-account reads without printing its contents.
6. Run `make create-jotta-archive-secret` from the branch checkout after a deliberate credential change.

The target reads every field before writing the Secret and refuses failed or empty reads.
The image copies a changed seed to the config PVC; otherwise it keeps the refreshed live token on that PVC.
A second client using a copied refresh token can invalidate the whole token family.
Never use the vault seed as another live client after deployment, and never seed Archive with Synced's config.
Do not restore an old OAuth config blindly after losing the PVC; establish a new independent login instead.
On an import mismatch, stop and investigate before another exchange.
A fresh exchange requires clearing the failed field in the operator session; delete the superseded temporary copy after success.

### Restore one Archive file

The drill restores ciphertext from B2, compares it with the NFS file and then decrypts it; it makes no Jottacloud call.

1. Suspend the Archive CronJob for the drill.
2. Start a bounded helper Job with the same image and only Archive B2, Kopia and crypt credentials.
3. Mount Archive NFS read-only.
   Keep config, cache and restored files in its temporary volume on the encrypted Talos SSD.
4. Connect Kopia read-only under a separate helper identity.
   Select the completed Archive snapshot.
5. Restore one nonempty ciphertext file smaller than 2 GiB, preserving its relative path and `.bin` filename.
6. Compare the restored ciphertext against the same NFS file with `cmp`.
7. Decrypt through a temporary crypt remote wrapping the restored directory, with filename encryption off and the Archive password.
8. Require successful decryption and a positive plaintext byte count.
   Do not print file contents.
9. Disconnect Kopia.
   Remove temporary files.
   Delete the helper Job.
   Resume the CronJob after verification.

Do not mount the live rclone config or heartbeat settings in the helper.
Do not run the image's backup entrypoint.
The 5Gi temporary volume must hold both ciphertext and plaintext.
No prior Synced restore drill is claimed.

## Node network

| Interface | IP | Purpose |
|---|---|---|
| `ens18` (LAN) | `10.100.0.100` | All `*.cynexia.net` A records point here |
| `ens19` (storage) | `10.10.10.10` | NFS traffic to `10.10.10.1`; Kubernetes misleadingly reports this as `InternalIP` |
| `tailscale0` | `100.85.18.48` | Remote access through the Tailscale mesh |

**Never use `10.10.10.10` as a DNS target** — the storage NIC is not reachable from the home LAN.

### Why the LAN NIC is static

Talos v1.12's controller-runtime DHCP4 client can NAK-loop on renewal if the boot lease didn't land on the reserved IP: Kea OFFERs the reservation cleanly, but the client REQUEST in the same transaction asks for the cached dynamic-pool address, so the loop never converges.
The resulting retry storm also trips RFC 5905 KoD rate-limiting on the gateway's NTP, which surfaces as `time.SyncController` errors that look like a clock problem and send you debugging the wrong subsystem.

`homelab/talos/machineconfig-patches/305-homelab-lan-network.yaml` therefore puts `ens18` on a static address and moves NTP to public servers (time.cloudflare.com, time.google.com, pool.ntp.org), so the cluster depends on the gateway for neither.
The OPNsense Dnsmasq reservation is kept as defense in depth.

### Gateway DHCP and local names

OPNsense Dnsmasq serves DHCPv4 on Home, Servers and IoT with 4000-second leases.
Unbound forwards `lan.cynexia.net` and the three reverse /24 zones to Dnsmasq on `127.0.0.1:53053`.
Kea DHCPv4 and its Control Agent are disabled; the Kea subnets and 30 reservations remain for rollback.

A Dnsmasq reconfigure restarts the daemon and empties `/var/etc/dnsmasq-leases`, its supplemental DNS `addn-hosts` file.
The actual DHCP lease database is `/var/db/dnsmasq.leases` and survived the 2026-10-09 reconfigure.
After any reconfigure, check a live lease on each VLAN and forward/PTR answers through Unbound.

## DNS (Route53)

Hosted zone for `cynexia.net`: `Z3409TNW35PGSS`.
The AWS CLI is authenticated on the workstation, so records are managed directly:

```bash
aws route53 change-resource-record-sets --hosted-zone-id Z3409TNW35PGSS \
  --change-batch '{"Changes":[{"Action":"UPSERT","ResourceRecordSet":{"Name":"<host>.cynexia.net","Type":"A","TTL":60,"ResourceRecords":[{"Value":"10.100.0.100"}]}}]}'
```

TTL is 60s, so after a change browsers need a hard refresh (Cmd+Shift+R) to stop using the cached target.

`cynexia.com` is a **different** zone on Cloudflare, used by the VPS cluster and by the homelab cloudflared tunnel (tunnel UUID `1a4245a3-5264-420c-9893-b45ff25a0214`, run from the `cloudflared` namespace).
It has nothing to do with Route53.

## Encryption at rest

Two independent layers, both live:

- **Kubernetes secretbox** — verified 2026-07-26 with a canary: the plaintext sentinel is absent from etcd and the `k8s:enc:secretbox:v1:` prefix is present.
- **Disk (LUKS2 + TPM2)** — since 2026-07-26 both pve3 NVMe partitions backing the Talos VM are LUKS2: the `vmdata` LVM (OS disk, etcd) and the user volume.
  They are auto-unlocked at host boot by the TPM through clevis (PCR 7, requires Secure Boot enabled).
  VM 100's disks point at `/dev/mapper/vmdata_crypt` LVs and `/dev/mapper/talos_ssd_crypt`.
  This covers etcd and every local-path PVC, including `health-dumps`, `influxdb-data` and `garmin-tokens` — which is why per-PVC encryption was recorded as superseded rather than skipped.

pve3 specifics that follow from that design:

- **Do not disable Secure Boot casually** — PCR 7 changes and both LUKS volumes refuse TPM unlock (designed anti-theft behaviour, proven in a live negative test).
  Routine BIOS updates survive because only PCR 7 is sealed against.
- **A new VM is encrypted iff its disks land on the `vmdata` storage** (the VG lives inside the LUKS mapper).
  Disks on `local` (the Proxmox root, ext4 on sda3) are NOT encrypted; the Proxmox root itself is deliberately unencrypted.
- Swap is `swap_crypt`, plain dm-crypt with a random `/dev/urandom` key per boot.
- **The hermes VM (103) has a nightly application-state backup.**
  The `hermes-pull` CronJob in the `backup` namespace SSHes to the VM at 02:00 UTC with a restricted forced-command key, runs `hermes backup`, and pulls the zip onto the `hermes-dumps` PVC; the 03:00 restic sweep carries it to B2.
  The zip covers `~/.hermes` only — config, credentials, `state.db`, sessions, profiles, skills, memories.
  Everything else on the VM (OS, systemd user units, tunnel config, `~/.local/bin` wrappers, the hermes-agent checkout) stays rebuild territory: rebuild the VM, reinstall hermes, then restore state with `hermes import`.
  The restore runbook, the wrapper script, and the key-rotation procedure are in [Hermes VM backup and restore](#hermes-vm-backup-and-restore); monitoring semantics are in [monitoring.md](monitoring.md#healthchecksio-checks).

Both Jottacloud staging trees on the HDD pool use rclone crypt (`DEST_REMOTE` in each workload ConfigMap).
Synced uses `jottacrypt`; Archive uses `archivecrypt` with an independent passphrase and filename encryption off.
Each passphrase (`JOTTA_CRYPT_PASSWORD` in its own 1Password item) is frozen by design: rclone crypt cannot rekey in place, so rotation is the re-encrypt procedure documented in the `mnbf9rca/jottacloud-backup` image README.
The Archive `RCLONE_CONFIG` uses `STRING` because this repository has proven its multiline `op read` path with that type; the vault protects it.

### Recovery: VMs don't autostart after a pve3 boot

That means the TPM refused to release the key — normally after a firmware or Secure Boot change.
On the Proxmox host:

1. `cryptsetup open` each volume using the recovery passphrases in 1Password (`op://Homelab/TPM/...`).
2. `vgchange -ay`
3. `systemctl start pve-guests`
4. Re-run `clevis luks bind` so the TPM can unlock unattended again.

### Hermes VM configuration layout and secrets

For operator-managed integrations, check the target profile on VM 103. Its live settings take precedence over dated repository snapshots. The Hindsight rollout exposed these hazards.

- **Plugin config resolves per `HERMES_HOME`, which makes it per PROFILE.**
  A profile is a separate Hermes home directory, so profile `<name>` reads `~/.hermes/profiles/<name>/<plugin>/config.json`.
  The path `~/.hermes/<plugin>/config.json` is not shared: it belongs to the *default* profile, whose home is `~/.hermes` itself.
  Each plugin loads the first source that exists — the profile's file, then a legacy shared path, then environment defaults — and **the whole file wins with no merging**, so malformed JSON presents as a config that reverted to defaults.
  Some keys accept an environment variable as a per-key fallback, but only when the key is absent from the file: **the file value wins over the environment.**
  Onboarding a profile therefore means copying the config file, not relying on a shared one.
- **Secrets are per profile and MUST go through hermes's 1Password integration** — `hermes -p <profile> secrets onepassword set VAR "op://Vault/item/field"` — never a plain value in `.env` or `config.yaml`. hermes stores its own `op://` reference in the profile's `config.yaml` and resolves it at start ("1Password: applied N secrets"), so no secret value rests on disk, and the nightly backup zip carries references rather than values for these.
  **`secrets op` and `secrets onepassword` are aliases**, not a contradiction: `hermes secrets` accepts `bitwarden`, `bw`, `onepassword`, `op` and `1password`, and its own help line reads `onepassword (op, 1password)`.
  Every spelling committed across `docs/` is correct as it stands.
  This was flagged once as a live contradiction and was a false alarm; do not "fix" it.
  **The VM's 1Password service account can read only the `hermes` vault.**
  That is the rule any new integration has to design around: **a reference the VM itself resolves must live in `hermes`; a reference the operator's laptop resolves and pipes over ssh may live anywhere.**
  An `op://Homelab/...` reference handed to the VM resolves to nothing, and hermes reports that as a config value that quietly stayed unresolved.
- **Do not trust the dashboard GUI as the writer of record — it fails in both directions.**
  It silently drops some writes: at least one field (the hindsight API server URL) reports saved and is not.
  It also persists too much, writing an API key into the plugin's `config.json` as **cleartext**, which defeats the 1Password integration and puts a live credential in the nightly backup zip.
  After any GUI session, read the config file back and delete any secret value you find there.
  Because the file wins over the environment, a stored key shadows the 1Password-backed variable until it is removed.
  To change a value reliably, edit the file and restart the affected gateway (`systemctl --user restart hermes-gateway`).
- **Never disable a toolset that shares its name with a provider plugin's feature.**
  `hermes tools disable memory` is the live case: `memory` names both a built-in tool and a toolset, and the toolset gates every memory provider's tools as well.
  Disabling it removes the provider's tools with no warning.
  Suppress the built-in tool through the profile's `config.yaml` instead (`memory: {memory_enabled: false, user_profile_enabled: false}`) and leave the toolset enabled per platform — `--platform` defaults to `cli`, and gateway platforms are separate keys, so check `hermes -p <profile> tools --summary`.
- **A tool listing is not evidence that a plugin's tools are absent.**
  `/tools` and `hermes tools list` render from the static registry, which knows nothing about provider plugins; provider tools are appended to the agent afterwards and never appear in either listing.
  Verify a plugin tool by asking the agent to call it, never by listing.

This section is the single copy of that contract.
A service runbook carries only its own wiring and points back here for the shared rules rather than restating them — `docs/operations/hindsight.md` is the worked example.

### Hermes VM backup and restore

The `hermes-pull` CronJob (`homelab/backup/hermes-pull.yaml`) pulls a full `hermes backup` zip from the hermes VM every night at 02:00 UTC onto the `hermes-dumps` PVC, where the 03:00 restic sweep replicates it to B2.
The zip contains the VM's live secrets in plaintext (`.env`, `auth.json`, MCP OAuth tokens), so its only permitted resting places are that PVC and the restic repository.
Delete any operator copy as soon as a procedure finishes with it.

#### What `hermes backup` captures

Facts verified on the VM and against the upstream docs (https://hermes-agent.nousresearch.com/docs/ — an `llms.txt` index and a full markdown mirror exist; fetch those rather than searching):

- The zip covers the entire `~/.hermes` home: `config.yaml`, `.env`, `auth.json`, `mcp-tokens/`, `state.db`, sessions, memories, skills, plugins, cron, all profiles, and the bundled node runtime.
  It excludes the `hermes-agent/` checkout, `backups/` itself (which is why the wrapper stages there — the staged copy can never recurse into the next night's zip), `state-snapshots/`, checkpoints, and SQLite sidecar files.
- It is safe against live services: `state.db` is copied with SQLite's `backup()` API, so both systemd user units keep running.
  Only **restore** requires stopping them.
- **Never pass `-q`/`--quick`**: it snapshots only `config.yaml`, `state.db`, `.env`, auth and cron — it drops profiles, skills and `mcp-tokens/`, which are exactly the irreplaceable set.
  The pull job's 100 MiB size floor exists to catch a quick-shaped zip if this ever regresses.
- `hermes profile export` is **not** a backup: it strips API keys by design, and session history stays in `state.db` regardless.
- Upstream provides no scheduling, retention, or encryption for these backups, which is why the resting-place rule above exists; the PVC and the restic repository are both encrypted at rest.
- Concurrent backups fail fast, never block: the wrapper's own flock exits 75, and a second `hermes backup` against hermes's internal `.backup.lock` exits 2 with "another Hermes backup is already running".
  A hung pull therefore always means the network or the VM, not lock queueing.

Two pieces of backup configuration live on the VM outside this repo.
This section holds their canonical copies — if you change any of them on the VM, change it here in the same sitting.

The forced-command wrapper, `/home/hermes/bin/hermes-pull-wrapper.sh`, mode 0755:

```sh
#!/bin/sh
# Forced-command wrapper for the k8s hermes-pull backup key.
# The key in authorized_keys can run ONLY this script. It supports two verbs,
# selected by the client's requested command (SSH_ORIGINAL_COMMAND):
#   backup  - run `hermes backup` into a staging file, then stream it on stdout
#   sum     - print the SHA-256 of the last staged zip
# Everything hermes prints (including the "1Password: applied 6 secrets"
# banner) is forced onto stderr so stdout carries zip bytes and nothing else.
set -eu

STAGE_DIR=/home/hermes/.hermes/backups
STAGE=$STAGE_DIR/k8s-pull.zip
PART=$STAGE_DIR/k8s-pull.partial.zip
LOCK=$STAGE_DIR/.k8s-pull.lock

verb=${SSH_ORIGINAL_COMMAND:-backup}
case "$verb" in
  backup)
    # One pull at a time. -n fails fast rather than queueing: the cluster
    # side has concurrencyPolicy Forbid, so a second concurrent call is
    # always a fault, never a schedule.
    exec 9> "$LOCK"
    flock -n 9 || { echo "hermes-pull: another pull is already running" >&2; exit 75; }
    rm -f "$PART"
    /home/hermes/.local/bin/hermes backup -o "$PART" 1>&2
    # CRC-test every member before publishing: catches a zip that hermes
    # itself produced corrupt. python3 is on the VM; unzip is not.
    python3 -m zipfile -t "$PART" 1>&2
    mv -f "$PART" "$STAGE"
    cat "$STAGE"
    ;;
  sum)
    sha256sum "$STAGE" | awk '{print $1}'
    ;;
  *)
    echo "hermes-pull: unknown verb: refusing" >&2
    exit 64
    ;;
esac
```

The restricted line in `/home/hermes/.ssh/authorized_keys` (the operator's own key line is separate and unaffected):

```
restrict,command="/home/hermes/bin/hermes-pull-wrapper.sh" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICrRo/NPnEnUk3mUY9SmdnENyzXqlo1LFoq3OHoSWZ79 k8s-hermes-pull
```

The public key is `op://Homelab/hermes-ssh-key/public key` (fingerprint `SHA256:YuIGosID1a0pwDM1IwBNuax5kHSSJRhwT3TQbp1xzEA`).
`restrict` disables PTY allocation, all forwarding, `~/.ssh/rc`, and every channel type OpenSSH adds in future releases — fail closed, nothing re-enabled.

### Hermes VM recovery

Use the [application runbook](hermes-vm.md#application-updates) for upgrades.
For a failed upgrade, restore matching source, environments, units and stores through [Rollback](hermes-vm.md#rollback).
The gateway serves the Webapp. The dashboard runs separately.

#### What is and is not backed up

Only paths under `~/.hermes` are covered by the nightly Hermes zip.
The private full recovery archive taken for maintenance is separate from the nightly zip.

| Path | In the nightly zip? |
|---|---|
| Profile state, env/config, workspaces and durable sandbox homes under `~/.hermes` | Yes |
| `~/.hermes/scripts/` and profile cron stores | Yes |
| `~/.config/systemd/user/` units and drop-ins | No |
| `/etc/hermes`, apt configuration and apt timer drop-ins | No; reinstall canonical files |
| `/var/lib/docker` images and container layers | No; durable host mounts live under `~/.hermes` |

#### Rebuild step

Install the gateway and dashboard with their upstream launchers.
Reinstall [managed terminal policy](hermes-vm.md#7-pin-the-docker-terminal-backend) before starting either unit.
Check every profile still has `TERMINAL_ENV=docker` in its own `.env`.

**`loginctl enable-linger hermes` is not optional and is easy to miss.**
Without it both user units die at the next automatic reboot, and the liveness check that would report the outage dies with them.
The failure mode, what catches it sooner and the command that confirms lingering are in [Lingering is a precondition](hermes-vm.md#lingering-is-a-precondition).

#### Network access

The trusted LAN can reach the VM directly. Cloudflare Access protects the published hosts only.
The dashboard uses the Uptime service token for monitoring and the shared email policy for browsers.
The gateway Webapp accepts the email policy and requires its own sign-in.
The retired phone credential applied only to the former chat interface.

#### Restore

Restoring replaces `~/.hermes` application state on a working hermes install.
Rebuild the OS; restore the state.

1. Get the newest zip.
   Same-day, from the PVC (`kubectl cp` needs a running container, so the helper pod sleeps):

   ```
   kubectl -n backup run hermes-restore --restart=Never --image=alpine/k8s:1.36.0 \
     --overrides='{"spec":{"volumes":[{"name":"dumps","persistentVolumeClaim":{"claimName":"hermes-dumps"}}],"containers":[{"name":"hermes-restore","image":"alpine/k8s:1.36.0","command":["sleep","3600"],"volumeMounts":[{"name":"dumps","mountPath":"/dumps"}]}]}}'
   kubectl -n backup exec hermes-restore -- sh -c 'ls -1t /dumps/hermes-*.zip | head -n1'
   kubectl cp backup/hermes-restore:/dumps/<that file> ./hermes-restore.zip
   kubectl -n backup delete pod hermes-restore
   ```

   Older, from B2 (any machine with restic; run under `op run --env-file=.env.tpl --`):

   ```
   restic snapshots --tag nightly
   restic restore <snapshot-id> \
     --include '/data/pvc-*_backup_hermes-dumps/hermes-*.zip' \
     --target ./restore
   ```

2. Copy the zip to the VM: `scp ./hermes-restore.zip hermes@hermes.cynexia.net:`
3. On the VM, stop the services first (the hermes docs require it for import):

   ```
   systemctl --user stop hermes-dashboard hermes-gateway
   ```

4. Import and verify (`~/.local/bin` is not on the non-login PATH):

   ```
   ~/.local/bin/hermes import ~/hermes-restore.zip
   ~/.local/bin/hermes config check
   ```

5. Verify the managed policy and Docker fallback in every profile before restarting the gateway and dashboard.
   Verify both published hosts.
6. For a fresh rebuild, install Hermes before steps 2–5 and complete `hermes setup` afterward.
   Run `loginctl enable-linger hermes` before enabling any user unit, or every one of them dies at the next reboot.
   Do not restore obsolete browser services or shared upload mounts from older backups.
   The daily liveness check and `unattended-upgrades` are a separate install as well — [hermes-vm.md](hermes-vm.md#installing-or-reinstalling).
7. Delete every operator-side copy: `./hermes-restore.zip`, the `./restore/` tree if step 1 used B2, and `~/hermes-restore.zip` on the VM.

**Cross-version caveat:** upstream does not document restore behaviour across hermes versions.
Restore onto the same or a newer version, never an older one.
After any version gap, run `hermes config check` and, if it complains, `hermes migrate` before starting the services.
If migration fails, install the version that took the backup (git install, so any tag is reachable), import there, then upgrade in place.

#### Key rotation

- **Client key**: generate a new ed25519 keypair into `op://Homelab/hermes-ssh-key`, append the new public key as a second restricted `authorized_keys` line (same options), run `make create-hermes-ssh-secret`, confirm the next nightly run goes green, then delete the old line.
  Two lines during the overlap means rotation never risks a missed night.
- **Host key**: changes only when the VM's sshd is reinstalled or the VM is rebuilt.
  The pull then fails closed on the mismatch — desired.
  From a trusted network, run `ssh-keyscan -t ed25519 hermes.cynexia.net`, update the `hermes-known-hosts` ConfigMap in `homelab/backup/hermes-pull.yaml`, and `make apply-homelab`.
  Host public keys are tier-3 identifiers; committing them is fine.

## Migration notes (Phase 4)

Services were deployed fresh with empty PVCs; app-level backups were exported from the old microk8s cluster through each service's own UI and imported into the new instance the same way.
No rsync-from-old-cluster data seeding was needed.

The old microk8s cluster was **decommissioned 2026-07-26** — no overlap concerns remain, and any lingering `--context=microk8s` instructions are obsolete.

## Operational gotchas

Symptom-first; the rules these imply for *writing* manifests are in `AGENTS.md`.

**Keel and apply alternate equivalent image spellings and restart a workload.**
Keel 0.22.4 ([source bc640168](https://github.com/keel-hq/keel/blob/bc640168f020ab1dc89842938d1883886242a40b/provider/kubernetes/updates.go)) writes Docker Hub images without a registry host, adds `library/` for official images, and supplies `:latest` when a tag is absent; every accepted update policy shares this path, including init-container updates. A later apply of a different spelling changes the pod template again, although both names resolve to the same repository. InfluxDB’s retained history shows Keel writing `library/influxdb:2` on October 21 and 28, 2026, and apply restoring `influxdb:2` on October 21; Traefik, netdisco and VPS database/snapshot containers showed the same pattern. Match the writeback form in git, including pinned sidecars: `library/<name>:<tag>` for official images, no `docker.io/` prefix, and an explicit tag. `check-renovate-scope` compares every non-digest image in a keel-annotated workload before its update-mode branches; repo-owned mismatches fail, while remote-base mismatches advise.

**An NFS PV stays `Released` and the replacement PVC stays `Pending`.**
NFS PVs use reclaim policy `Retain` and keep their `claimRef` after the PVC is deleted, so they won't auto-bind:

```bash
kubectl patch pv <name> --type=json -p='[{"op":"remove","path":"/spec/claimRef"}]'
```

**A pod is rejected with a PodSecurity violation.**
The cluster enforces PSA `baseline`. hostPath / hostNetwork workloads need their namespace elevated to `privileged` through labels in `homelab/bootstrap/namespaces.yaml` (as `traefik` and `backup` already are).

**Open SABnzbd settings when the ingress refuses access.**
Forward a local port directly to the pod to avoid the blocked hostname and forwarded headers.

```bash
kubectl --context cynexia-homelab -n downloads port-forward deployment/sabnzbd 8080:8080
```

Open [Config → Special](http://localhost:8080/config/special) and follow the matching instructions below.
Stop the port forward with Ctrl+C after saving.

**SABnzbd reports “X-Forwarded-For received while verify_xff_header is off”.**
[The proxy check](https://github.com/sabnzbd/sabnzbd/releases/tag/5.2.0) rejects forwarded requests when verification is off or the sending proxy is untrusted.
This affects the browser and every download client that uses the same ingress.

1. Compare the peer in the refusal with the default gateway from `kubectl --context cynexia-homelab -n downloads exec deployment/sabnzbd -- ip route`.
Confirm the gateway belongs to the node’s `cni0` bridge with `talosctl --context cynexia-homelab -n <node> get addresses`.
Traefik uses the host network, so this address follows the node’s pod range across pod replacements and image updates.
Recheck it after a node rebuild, a network change or a move to another node.
2. In **Config → Special**, set `xff_trusted_hosts` to that single verified IPv4 address and enable `verify_xff_header` in the same save.
SABnzbd also matches the IPv4-mapped IPv6 form shown in the error.
Both settings persist in `/config/sabnzbd.ini` on the configuration volume.
The configuration API silently skips these protected settings.
3. After replacing the pod, confirm both settings and load the page through the ingress.
Repeat with `curl -fsSL -H 'X-Forwarded-For: 203.0.113.1' https://sab.cynexia.net/ -o /dev/null`.
Both requests should succeed.
If SABnzbd treats the supplied address as the client, stop and check Traefik’s header handling.
Run the connection test in each enabled downloader configuration.

**Keep the trust list explicit.**
An empty list falls back to private networks under the default local ranges.
Other processes using the node network share Traefik’s address and can claim a local client address.
Private sources already count as local by default, but a trusted sender can still claim a local address if the local ranges are narrowed later.
Leave external access and local ranges unchanged.

**SABnzbd reports “Hostname verification failed”.**
Use the local port forward above to open **Config → Special**.
Add the ingress hostname to `host_whitelist` and preserve the existing names.
This check is independent of forwarded addresses.

**Linuxserver (Alpine-based) containers can't resolve DNS.**
Alpine's resolver misbehaves under Kubernetes' default DNS policy, so every affected Deployment sets:

```yaml
dnsPolicy: None
dnsConfig:
  nameservers: ["8.8.8.8", "8.8.4.4"]
```

**An Ingress serves the wrong certificate, or none.**
Traefik serves `wildcard-cynexia-net-tls` as its default cert through the file-provider ConfigMap in `homelab/bootstrap/traefik/traefik.yaml`.
Ingresses therefore need **no** `tls:` block — just the `host:` rule.
Adding a per-Ingress `tls:` block reintroduces the cross-namespace TLS secret replication problem this design avoids.

**keel silently downgraded a service to an ancient version.**
The Deployment is missing `keel.sh/match-tag: "true"`.
Without it, keel's `force` policy watches the image name across all tags, finds the newest digest, then rewrites the tag to whatever sits in the image's `org.opencontainers.image.version` label — for linuxserver images that's the upstream app version, which usually also exists as a years-old Docker Hub tag.

**`kubectl apply` reports `configured` for the same resources every run.**
Expected and benign — see [apply-workflow.md](apply-workflow.md#configured-is-not-drift).

**Cluster access problems** (`connection refused` on 127.0.0.1:8080, missing PGP key, `node not found`) are in [omni-access.md](omni-access.md#troubleshooting).
