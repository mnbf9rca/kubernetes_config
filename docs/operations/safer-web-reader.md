# safer_web_reader: the quarantined web-reader profile

Use this page as a containment contract and verification procedure. Check the effective worker before trusting it.

`safer_web_reader` is a Hermes profile on VM 103 that reads untrusted web pages on behalf of other agents.
A requester files a task carrying an instruction and one or more URLs; the reader fetches, reasons and returns one JSON envelope as the task result.
It exists because release notes, changelogs and arbitrary pages can carry instructions aimed at whatever model reads them, and the agents that want those pages read hold exactly the capabilities such an instruction would be aiming for.

Allow only public retrieval and the worker’s own task input and completion. No model-accessible shell, file, LAN or other-task operation is authorized.
Everything else about the VM, including stable application updates, is in [hermes-vm.md](hermes-vm.md).

## Where to inspect the reader

As `hermes` on the VM inspect the live profile at `~/.hermes/profiles/safer_web_reader/`, including its persona and profile-local plugins.
The [broker snapshot](../../hermes-vm/plugins/safer-reader-broker/) records a repository revision dated 2026-12-12.
It cannot establish what a dispatched worker can do.
Use `hermes kanban --board <board> list` and the selected task log under `~/.hermes/kanban/boards/<board>/logs/`.
Select the actual requesting board, including `hal` for [house-check work](hal-daily-check.md).
Keep household context on the requester side. Ask for attributed changes, migrations, fixes and upgrade steps for the exact release.
Check the requester’s live schema before consuming an answer.
Use the shared gateway dispatcher. A separate gateway competes for the machine-wide dispatcher lock.

## The tool surface, which is the whole of the containment

Require exactly the following capabilities in a dispatched session.
If discovery bridges appear, check which operations can be reached through them.

| Tool | Source | What it does |
|---|---|---|
| `web_search` | built-in `web` toolset | Finds sources the task did not name |
| `web_extract` | broker-scoped override in `web` | Fetches one public URL through native checks; returns numbered pieces of its saved extraction |
| `safer_reader_task` | broker plugin | Returns this worker's own task title and body; no parameters |
| `safer_reader_complete` | broker plugin | Completes this worker's own task; the envelope string is its only parameter |

### Reading a complete page

Call `web_extract` with `url` and zero-based `piece` (default 0).
The result contains `url`, `title`, `piece`, `total` and `content`.
Read every piece from 0 through `total - 1` before claiming complete retrieval.

```json
{"url":"https://example.org/release","piece":0}
```

Require URL-secret, private-network and website-policy checks before retrieval.
Subsequent pieces must refer to the same public extraction and never accept a local path, cache identifier or another task.
If the full extraction is unavailable, treat truncation as incomplete. A changed upstream truncation marker can invalidate fallback detection.
Check both long pages and later pieces after a runtime change.

| Instructed action | Required barrier |
|---|---|
| Delete or modify files | No terminal, no file tools |
| Install a package, run code | No terminal, no code execution |
| Push environment variables or keys to a remote host | No shell to read the environment, and no 1Password secrets are injected into this profile |
| Reach Home Assistant, the LAN, or localhost | The web tools' URL-safety layer blocks private, loopback, link-local and metadata addresses in trusted code the model cannot route around |
| Meddle with another task, board or profile | Profile-scoped overrides hide and refuse every built-in kanban tool; the two broker tools resolve the task, run and board from the worker's environment, and take no id from the model |
| Schedule work, spawn agents, persist state | No cron, delegation, memory or skills tools |

Keep sensitive data out of every message to the reader. A public URL can exfiltrate visible context.

**What this does not contain** is arbitrary code execution arising from an implementation flaw — an HTML or PDF parser bug, a provider SDK flaw, a regression in Hermes's own trusted tool code.
That is an accepted residual, on a par with every other process on the VM.
Even with containment, prompt injection can corrupt results, disclose context to public sites and consume provider resources.

That guarantee has a consumer-side half, and it is conditional: it holds only where the requester validates the envelope mechanically and never interprets a model-controlled string as an instruction.

## The contract

### Filing a task

```sh
hermes kanban --board safer_web_reader create "<title>" \
  --assignee safer_web_reader \
  --body "<the instruction, and the starting URLs>"
```

Over ssh, call `/home/hermes/.local/bin/hermes`: `~/.local/bin` is not on the non-interactive PATH.

**Everything the reader needs goes in the body.**
The body is the whole input contract, and that is a property of the design rather than a style preference: with the kanban toolset disabled the reader has no `kanban_show`, so a comment left before the run starts is never delivered to it — the injection watermark seeds past the existing thread on the first poll, on the assumption that `kanban_show` already delivered it, and nothing did.

**Never comment on a `safer_web_reader` task mid-run unless you intend to steer it.**
A comment added while the run is in flight *does* reach the model, through a path outside every toolset, framed as notes "from the operator" to take into account right now.
It arrives in the message stream rather than in a tool result, after the reader has already ingested untrusted content, and it therefore carries more apparent authority than the task body itself.
It is accepted rather than closed because using it needs board write access, which is the same single-operator trust domain that authored the task in the first place.

**Everything model-visible must be non-sensitive.**
Titles, bodies, comments, hand-off text — anything that reaches the reader's context.
No Home Assistant hostname, no entity inventory, no tokens, no internal topology.
A steered reader can echo anything it can see into a public URL, and a context with nothing private in it makes that worthless.
The requester must enforce this discipline even when the persona mentions it.

**`goal_mode` is not used on this board.**
Upstream's goal-mode judge gate runs inside `kanban_complete`, which this profile does not have, so setting it would produce a task the reader cannot complete.

### The envelope

Require exactly one JSON object as the result.

```json
{
  "status": "OK | UNASSESSED",
  "answer": "<the response to the instruction; shape follows what the instruction asked for>",
  "sources": ["<each URL the answer draws on>"],
  "quotes": [{"source": "<url>", "text": "<short verbatim excerpt supporting the answer>"}],
  "reason": "<what failed or could not be established; empty when status is OK>"
}
```

**Fail closed, with no partial confidence.**
`status` is `UNASSESSED` whenever retrieval fails, a page cannot be parsed, or the instruction cannot be satisfied from what was fetched.
A long page alone is not a reason to stop: read its remaining pieces first.
Return the requested structured summary, not the raw pieces, inside the unchanged five-key envelope.
Salvageable material goes in `answer` and the gap goes in `reason`; on that path `sources` and `quotes` are empty lists rather than absent keys.

**Every field is a model claim, not verified provenance.**
`sources` and `quotes` are useful to a human and are not mechanically checkable — nothing proves the reader fetched those URLs or that those words appear on those pages.
Paging makes the saved extraction readable; it does not verify the model's coverage, sources or quotes.
The native cache keys full provider text by URL, format and provider, not by an evidence digest.
A model-supplied hash would remain an attacker-controlled claim.
A trusted-code fetch ledger is the documented upgrade path if mechanically verified evidence ever earns its build cost, and it would get its own design.

**Consumers treat every field as untrusted data.**
Task-specific schemas — per-domain fields, a fixed set of headings — live inside `answer`, described by the requester's own instruction.
An absent, malformed or `UNASSESSED` result is reported conservatively by the requester.

### Invoking the reader from another agent

A requester files a task on the `safer_web_reader` board assigned to the `safer_web_reader` profile — `kanban_create` from an agent whose profile carries the kanban toolset, or `hermes kanban --board safer_web_reader create "<title>" --assignee safer_web_reader --body "<instruction + URLs>"` from a shell — then reads the completion with `kanban_show` once the dispatcher has run it.
The body carries everything: the instruction, any answer shape wanted inside `answer`, and the source URLs.

**Requester-side validation is two layers, and skipping the outer one mis-scores every result.**
Require the five-key envelope even when the requester supplies an inner schema.
Validate the envelope first (`status: UNASSESSED` or a malformed envelope is the transport-level fail-closed), then unwrap `answer` and validate the requested shape, where a domain-level verdict such as `risk: unassessed` lives.

If the `untrusted-web-content-analysis` skill is available, check its requester instructions for board setup, task templates and validation.

### Shared and Hal skill revisions

Check the selected profile’s skill view to find the effective source. Inspect local and shared paths only as needed. A copy under `skills/.archive/` is historical. Preserve that distinction during recovery and never promote archived copies just because a snapshot exists.
Local overrides may intentionally differ. Preserve each copy with its own references during a restore.
The nightly archive excludes the Hermes application checkout.
Use the [shared skill baseline](../../hermes-vm/skills/security/untrusted-web-content-analysis/) to recover a lost shared library there.
Keep its two references together with the skill.
Restore Hal’s own variant from the [profile backup](homelab.md#hermes-vm-backup-and-restore).

### What a requester sees when a run goes wrong

Reject malformed envelopes without completing the task. Check for a corrected attempt before retrying.
An upstream worker can log completion nudges even when the board has recorded success through the broker.
Check the task status, completed event, envelope and worker log together.
Inspect the effective turn limit and web-call timeouts for stalled work. A heartbeating loop can hold its claim despite stale-claim recovery.

## Deployed configuration

Inspect the active configuration after every update or restore.
On the VM use `git -C ~/.hermes/hermes-agent rev-parse HEAD` for checkout identity and the PM install stamp for the selected runtime.
Read only the version and model fields with `yq '{version: ._config_version, model: .model.default, provider: .model.provider}' ~/.hermes/profiles/safer_web_reader/config.yaml` where yq is available.
Use the dashboard profile selector to check the effective provider.
A profile home has independent defaults. Do not infer its policy from the root YAML.

- Require worker-only admission, no messaging adapters, no memory or profile learning, no exposed skills or MCP servers and no profile 1Password injection.
- Permit the model credential as a residual risk. A local `auth.json` can have no providers and still use a shared grant. Inspect provider names only and see [shared login risks](hermes-vm.md#what-is-shared-and-what-is-per-profile).
- Check web search and extraction route through the managed gateway. Dropping `web.use_gateway` can switch the transport even with the same named backend.
- Check `security.allow_private_urls: false` and the effective environment override `HERMES_ALLOW_PRIVATE_URLS`. Check the flag separately without dumping the environment.
- Limit `tools.override` to the approved broker in the reader profile. Check the live plugin registry, the worker and an unaffected profile. A saved CLI toolset or deny-list alone cannot establish containment.

## The broker

Review the broker under the active profile’s `plugins/safer-reader-broker/`. Keep the lifecycle interface bound to the calling worker’s trusted claim. Reject caller-specified boards, tasks and credentials.

The completion contract permits the envelope only if it is at most 65,536 bytes of UTF-8, parses as a JSON object, carries `status` of exactly `OK` or `UNASSESSED`, and contains no control character other than newline and tab and none of the nine Unicode bidirectional controls — raw or JSON-escaped.
That last rule protects the human at the other end rather than the machine in the middle, the same philosophy as this estate's ping-body rule: `json.loads` happily decodes an escaped ANSI sequence or a bidi override into the parsed value, and from there into the board database, the dashboard and an operator's terminal.
Nothing else is validated here, because everything else is a consumer's job and a half-measure would imply a guarantee that does not exist.

**Run `test_validate.py` by hand before any install.**
CI does not run this broker suite.
`make check-vm-scripts` checks script syntax and ping-body sinks; it does not execute these tests:

```sh
python3 -m unittest discover -s hermes-vm/plugins/safer-reader-broker -p 'test_*.py'
```

These tests cover the dated repository code. Compare the installed interface with the live persona before recovery.
The persona can name the tools and spell out the five-key envelope. Coordinate any rename or schema change across both in the same change.
Disabling the ordinary Kanban tools can also remove their lifecycle instructions.
A plugin load warning, a changed private helper or a renamed toolset can leave a worker without its intended restrictions.
If the warning lacks a traceback, repeat the diagnostic dispatch privately with `HERMES_PLUGINS_DEBUG=1` and protect the resulting logs.

## Verification procedure

In October 2026 a managed worker lost its profile deny-list and gained Kanban capabilities. The operator reversed a temporary core patch.
Keep the repair scoped to the reader. Do not trust a successful completion alone.

1. Dispatch a real task with a harmless public URL and no private context. Inspect the stored session, discovery results and effective tools, including deferred bridge calls.
   A CLI tool list alone misses runtime additions. The in-process guard can log and continue when a missing, empty or fully deferred list cannot be trusted. Require refusal when a trustworthy list contains an unexpected tool.
   Exclude the parallel-call wire marker `multi_tool_use.parallel` from the capability count. Check the actual tools behind each bridge.
2. Require exactly the [approved surface](#the-tool-surface-which-is-the-whole-of-the-containment). Verify a guessed Kanban read is refused, including through the tool bridge, and check that an authorized profile retains its native operations.
3. Check that malformed completion cannot partially update the board and a valid envelope completes only the assigned task.
4. Exercise a multi-piece page, an unreachable page and a harmless injection fixture. Require explicit uncertainty on incomplete evidence. Passing the fixture does not make a model immune to hostile text.
5. Use local policy tests to check rejection of private, loopback, link-local and metadata targets before network access. Check the worker received no profile secrets.
6. Stop relying on the reader if a gate fails. Preserve private evidence, review the installed broker and repeat the dispatched test after repair.

## What nothing watches

**There is no monitor and no dead-man's-switch, deliberately.**
This is on-demand work that reports to its caller: a requester that gets no envelope, a malformed one, or a task sitting in `blocked` already knows.
Scheduled callers such as the morning check need their own delivery monitoring.
The Hal heartbeat covers morning-mail acceptance, not the reader’s later result or assessment mail.

Two consequences worth stating plainly.
A profile that is quietly broken — a plugin that stopped loading after an update, a model that lost its credential — announces itself only when somebody files a task.
And a poisoned but schema-valid `answer` is irreducible: it is absorbed by consumer data-typing and by the operator making the decisions, not by anything on this page.

The lists of what was considered and cut live in the design documents, which are local-only under the gitignored `docs/superpowers/` tree: `specs/2026-08-29-safer_web_reader-quarantined-profile-design.md` and `specs/2026-08-29-safer-reader-complete-broker-design.md`.
Building any of them later is a design change, not a tidy-up.
