# Agent teams

Operator rulings of 2026-09-20 define this repository's multi-agent working arrangement; the 2026-10-29 ruling clarifies seat identity.

## Three seats, one workspace

Herdr is a terminal multiplexer that recognises coding agents in its panes and exposes them through the `herdr` command line.
Seats are identified by harness type in this repository's Herdr workspace, not by tab label or agent name.
The Codex agent is the builder; the Claude agent that is not the chief of staff is the reviewer; generic subagents do not replace them.
If `herdr agent list` shows no candidate or multiple candidates of the required harness type in this workspace, the chief of staff asks the operator which tab to use and waits for confirmation; it does not guess.
Address the selected agent by its pane ID from `herdr agent list` or by its current name.
The builder uses an isolated Git worktree branch within the shared repository.
Every seat that edits files creates its worktree with its harness's own worktree tool and removes it when the pull request merges; the two permitted locations and the reasons are under [Worktrees](#worktrees).

| Seat | Responsibility |
|---|---|
| Chief of staff | Operator conversation, interpretation of the operator's intent, work classification and delegation. |
| Builder | Specifications, implementation plans, code, documentation and commits. |
| Reviewer | Independent review and read-only verification, using the most capable model at high effort. |

The chief of staff keeps its context clean.
It is the operator's interpreter, not their stenographer.
How it interprets the operator and when it may dispatch are under [Dispatch rules for the chief of staff](#dispatch-rules-for-the-chief-of-staff).
It carries the operator's intent, so interpreted, into the brief the builder works from before the builder writes the specification.
It does not read inventories or diffs, or write specifications or plans.
It rules on disagreements, defective plans and the escalations defined below.
The builder writes the specification and implementation plan.
Operator ruling, 2026-10-29: the chief of staff approves both the specification and the implementation plan once each has cleared review; the 2026-10-08 ruling that the operator approved specifications is superseded.
After those approvals, the builder writes the code and documentation and commits on its isolated worktree branch.
The reviewer reviews each artifact in turn.
Design review includes the [deletion seat](#design-and-scope-rules): identify unnecessary machinery and what deleting it would lose.
Task reviews give separate spec-compliance and quality verdicts.
The reviewer holds `kubectl`, `talosctl` and `omnictl` access for read-only verification.
Access does not authorize changes to a cluster.

## Before the operator leaves

Pre-warm SSH, both kubectl contexts, omnictl and talosctl access for every seat.
Create each worktree, run `scripts/reauth.sh` from the main checkout to authorize its `.envrc`, and only then open that seat's tab and start its agent.
Every seat runs `scripts/reauth.sh --seat` when it starts to check its inherited service account token and warm SSH, kubectl, omnictl and talosctl access without loading any `.envrc`.
If `OP_SERVICE_ACCOUNT_TOKEN` is absent, the seat stops and asks to be restarted from a shell where direnv has loaded; the reason is under [Secret flow](apply-workflow.md#secret-flow-1password--op-run--envsubst--kubectl).
Use [Omni access](omni-access.md) for setup and authentication.
The kubectl contexts are `cynexia-homelab` and `cynexia-vps`.
A browser sign-in prompt during unattended work blocks that seat until the operator returns.

## Direct review and file handovers

The plan tooling creates the subagent-driven-development (SDD) workspace at `.superpowers/sdd/<plan>/`.
This tree is gitignored across clones.
SDD holds the briefs, reports and verdict files used for handovers.
Every handover carries a file path there, never pasted artifact or command output.
A pasted report or diff stays in the recipient's context for the rest of its session; a path costs one line.
Use absolute handover paths.
The main checkout and a worktree can hold different files at the same relative path.
A short routing message can also carry the commit range and verdict.

1. Write the artifact and report in the locations required by the plan.
2. Commit the implementation or documentation on the worktree branch.
3. Send the reviewer the report path, brief path, changed file paths and commit range.
4. Write the review verdict to an SDD file.
5. Reply directly to the builder with the verdict path and verdict.
6. Fix the Critical and Important findings in one commit.
7. Send the next report path and commit range.
8. Repeat within the limits below until clean or escalated.
9. Tell the chief of staff the result and final report path.

Steps 4 and 5 belong to the reviewer; the builder performs the other steps.
The chief of staff does not relay reports, diffs or findings between them.
Unresolved disagreement or a defective plan goes to the chief of staff as an SDD file path.

## Loop governance

### Limits and batching

Task reviews allow at most three fix rounds.
A disputed finding escalates after two rounds even inside a task review.
Escalate any finding still open after the third fix round.
Spec and plan reviews allow two rounds.
Whole-branch reviews allow one fix wave and one scoped re-review.
Escalate anything left after those limits.
Only Critical and Important findings re-enter a loop.
Put Minors on the ledger's deferred list.
Fix deferred Minors in one batch at the end, or leave them deferred.
Do not re-raise a deferred Minor.
Re-review only the fix diff.
Fix all findings admitted to a round in one commit.
Send one re-review request for that commit.
Never make one commit per finding.
The reviewer sends one ranked report per request.
Dispatch small same-shape work, such as table rows or the four secret edits, as one batch.
Review that batch once.

### Ownership and waiting

After a review, the next move belongs to the builder.
Run every step your credentials and tools allow, and ask the operator only for what [Dispatch rules for the chief of staff](#dispatch-rules-for-the-chief-of-staff) lists.
Re-prompt once after fifteen minutes without a reply, then escalate continued silence to the chief of staff.
Operator ruling, 2026-09-20: never run long tasks synchronously.
Never block your turn on another seat or cluster Job for more than about one minute.
Start a background monitor or background wait, then continue other work or end your turn.
For Herdr agents, poll `herdr agent get <pane-id-or-name>` in the background and report `done` or `blocked`.
For cluster Jobs, poll the Job's conditions in the background and report completion or failure.
Use foreground `herdr agent wait` only for waits known to take less than one minute.
Hand external waits longer than fifteen minutes to a background monitor in the chief of staff's session.

### Ledger and reports

The builder maintains `.superpowers/sdd/<plan>/progress.md`, the ledger.
The chief of staff reads it on demand.
The builder sends the chief of staff one line at task start, task completion and each escalation.
The completion line includes the verdict.
The builder sends no per-round updates to the chief of staff.
The chief of staff reports to the operator only at milestones: spec ready, plan ready, deployed or blocked.
A decision only the operator can make is also a reporting milestone.
Every message to the operator follows [Messages to the operator](#messages-to-the-operator): verdict first, then what needs the operator, in plain English, with absolute paths for every file named and the agent's working state left in the ledger.
This applies to the chief of staff's replies and to anything an agent sends on the operator's behalf, such as Hal's morning email.

### Escalation

Escalate findings that contradict the spec or plan to the chief of staff.
Escalate irreversible actions, and cluster changes outside the task's plan, to the chief of staff.
Escalate a diff resource the branch never touched, or a guard failure outside the task's files.
Escalate disagreements that survive two rounds, or a silent seat after one re-prompt.
For an unresolved finding, write the finding verbatim and the builder's counter-position in one SDD file.
Send its absolute path to the chief of staff.
The chief of staff's ruling is final.
Record that ruling in the ledger.

## Dispatch rules for the chief of staff

**Use three seats for multi-agent work: chief of staff, builder and reviewer.**
Any request that names a subagent, Codex, a reviewer or multi-agent work is routed through those three seats, whatever words the operator used for it.
The chief of staff interprets before it dispatches: it works out what the operator's words mean for this request, for this project and for how the operator works, replays that reading in a few plain sentences, confirms it when the matter is complex, and then acts at that scope.
It never passes the operator's words on verbatim, and it never narrows a general remark to the single instance in front of it.

It dispatches nothing until the operator has agreed the brief: it writes the brief, shows the operator what it says in a few plain sentences, and waits for the word.
A question from the operator, a sketch, or a correction is not agreement; "agreed", "go" or an equivalent is.
**An explicit instruction to dispatch is the agreement.**
When the operator's own message orders the dispatch, the chief of staff writes the brief, sends it, and then tells the operator what it sent; it does not stop to ask "Go?".
The wait is for work the chief of staff proposes itself, or a scope it has widened beyond what the operator ordered.

- Operator ruling, 2026-12-08, after a chief of staff answered "dispatch builder to read release notes" with two briefs and a request for permission: "of course an instruction to 'dispatch...' means dispatch".
- Operator ruling, 2026-10-18, after a chief of staff dispatched three briefs in one afternoon before any of them had been agreed: "didn't I explicitly tell you to stop dispatching things until we've agreed them".
- Operator ruling, 2026-10-17: the seat exists to spare the operator long explanations in a text conversation; an agent that captures what was said and relays it is not doing the job, and relaying words back and forth is the failure the seat exists to prevent.

The chief of staff reads this document before dispatching anything and follows its seat identity and addressing rules.
The chief of staff does not read inventories, diffs or cluster state itself; those belong to the builder and the reviewer, and reading them is what fills the context the seat exists to keep clean.
Pass handovers as file paths under `.superpowers/sdd/<plan>/`, never pasted output, with the chief of staff outside that loop.
Run every step your credentials and tools allow, including restore drills with the job key; ask the operator only for private-vault access, browser sign-in or publication approval not already granted by a standing ruling.
On 2026-09-29, a chief of staff was asked to "get subagent or codex to review" an upgrade; it dispatched two generic Claude subagents and read the cluster inventories itself without opening this document.

**Fit the worker and its model to the job, and name the model in every dispatch** (operator ruling, 2026-12-21).
Split a task by what each part needs.
Give a local subagent only the part that needs a tool held by this session alone, such as the chief of staff's Home Assistant connector.
Send parts any seat can do, such as reading public documentation or a vendor's release notes, to the builder or another existing seat.
On the day of the ruling, a wake-word investigation gave one local subagent both the Home Assistant reads and the firmware's public documentation; the documentation reading could have gone to the builder.
Use the least expensive model that will do the work well, and keep the most capable model for work that needs it, such as the reviewer seat.
A subagent started without a model named inherits the session's model, which is often the most expensive one, so the dispatcher names the model explicitly every time.
The same day, routine Home Assistant configuration audits and edits through the MCP connector ran on the session's top-tier model by default when Opus would have done; the operator ruled Opus for that work.
Changing model means starting a fresh subagent, which loses the earlier one's context, so switch at a natural break in the work, such as when research has produced an answer.

**The three seats scale down for documentation-only work.**
A change that touches only Markdown, or a test or script copy that no running job executes, takes the light path: the builder edits the files in a worktree, installs any VM copy, and opens the pull request; the chief of staff reads the diff and the checks, then merges once review and checks pass.
No written brief, no reviewer round, no report, and no scope question over a sentence.
The full loop is for anything that reaches a cluster, the VM's running code or configuration, or a credential.
Operator ruling, 2026-10-24, after a five-file runbook fix went through a brief, a worktree, a reviewer round, two handover documents and a scope decision for removing three words: the fix was right-sized, the ceremony was not.

## Worktrees

**Agent work happens in an isolated git worktree, never in the main checkout** (operator ruling, 2026-08-27).
**Create the worktree with your harness's own worktree tool, and never with a hand-run `git worktree add`** (operator ruling, 2026-11-15).
Claude Code's `EnterWorktree` tool puts it at `.claude/worktrees/<name>` under the main checkout, which `.gitignore` already covers.
Codex's own worktree feature puts it under `~/.codex/worktrees/`.
Those are the only two places a worktree of this repository may live: never `/tmp`, a scratch directory, a sibling of the checkout or any other path.
A worktree anywhere else is invisible to the harness that should clean it up, may sit outside what the sandbox can read or authorize, and leaves an entry in `git worktree list` that outlives its directory.

**Whoever opened a worktree removes it when its pull request merges or the work is abandoned**: run `git worktree remove <path>`, then delete the branch.
`scripts/reauth.sh` checks every registered worktree, so one left behind fails every later run once its `.envrc` falls behind the main checkout's, until somebody removes it.
On 2026-11-15 that list held one worktree in `/private/tmp` whose directory had already gone and one under `.claude/worktrees/` whose pull request had merged, and the second failed the operator's re-authentication.

Several agents and sessions share the main checkout at once, so its current branch is not yours to assume: run `git branch --show-current`, confirm it, and only then commit.
A guidance edit that day landed on another agent's branch because the shared checkout had been switched mid-flight.

## Design and scope rules

**New machinery earns its place or it does not ship.**
A resource, a probe, a check or a verification step is justified only if it (a) serves the application, (b) protects against lockout or data loss, or (c) feeds detection machinery that already exists.
Everything else is ceremony — cut it while you write it.
Four questions decide the common cases; all four fired on the one-day pinepods deployment (2026-08-27):

1. **Does an existing dead-man's-switch already alert on this?**
   Then do not add a step that re-confirms it.
   A gate on next-morning restic confirmation detected nothing the gate's own alert would not, and the overnight wait held a deployed-but-unmerged branch open — the [last-apply-wins window](apply-workflow.md#concurrent-deployed-but-unmerged-branches-are-last-apply-wins).
   **The deploy-then-merge gate is workload health, not a backup cycle.**
2. **Does the helper have exactly one consumer and the app's own lifecycle?**
   Then it is a second container in the app's pod, not a Deployment plus Service plus DNS name: folding a single-consumer Valkey cache back in deleted two resources and a probe and lost nothing.
3. **Can this acceptance criterion fail at runtime?**
   One that can only fail if you mis-edit the files you just reviewed is reading your own diff — delete it.
   "Port 8042 is unreachable from outside" asserted the absence of config the design never wrote.
4. **Does a constant encode a count taken from somewhere else?**
   Re-derive it from that source rather than from your model of it, and confirm it against the live value after the apply.
   `IMAGE_FLOOR` counts deduplicated images across every container of every keel-annotated workload, so one two-container workload moves it by two.

**A runbook an agent executes is simple steps plus latent sharp edges, and nothing else.**
A line earns its place if it is a step, or a hazard the agent cannot discover at the moment it fails.
Anything observable at failure time gets no pre-scripted diagnosis: the agent reads the error then.

**Rigour is calibrated to the stakes, and this is a homelab, not a Mars rover.**
Keep the checks that prevent lockout or data loss.
Drop soaks, staged rollouts and the rest of the ceremony, and fix forward when something breaks.

**A design review needs a seat whose only brief is deletion.**
Brief one reviewer to hunt for machinery that exists to feel rigorous and name both what to delete and what of value is lost, then verify each finding adversarially — tell the verifier that "protects against neither lockout nor data loss" argues **for** the finding.
That seat found four deletions two other reviewers missed (2026-08-27); the spec or plan's own author cannot fill it.

**An agent must not disable or descope a product feature in the operator's name.**
Present what it does and its cost, then let the operator choose whether to enable it.

**API cost is capped at the vendor, never in agent code.**
The operator sets spending limits in each provider's billing dashboard, and that is the whole of the cost control.
An agent does not add call counts, token allowances, daily budgets, fetch quotas or reservations of its own to bound spend, whether in a spec, a plan, a review finding or code.
Such limits are hidden policy: they fail silently, they carry exhaustion from one run into the next, and they twice left Hal unable to do its job while every guard stayed green.
The only limits an agent may add are operational: a timeout or size bound that stops a hang or a runaway from blocking the output the job exists to produce.
Each one is generous, applies to one run only and is forgotten when the run ends, and when it fires the job says so in its output rather than failing quietly.
Operator ruling, 2026-10-18, after agents had carried a thirty-two-calls-a-day cap through three specs and a chief of staff had approved it in the operator's name: "api costs are capped at the vendor and stop applying arbitrary, hidden limits".

**An operator ruling beats a review finding.**
Once the operator has chosen an approach, a finding against it is input for fixing that design, not grounds to reopen the decision.
Harvest the finding's fixes into the chosen design, and state the contradiction in one sentence only.

## Messages to the operator

**Anything that asks the operator to act follows Simplified Technical English rules.**
A review request, a runbook step, a question, a pull request body: one instruction per sentence, at most 20 words, imperative and active, every term defined or already in `AGENTS.md`.
Explanatory prose, the reasons behind a rule, stays in ordinary clear English.
Operator ruling, 2026-09-06: the operator reviews under time pressure and an instruction that takes two readings is a fault.
Operator ruling, 2026-09-20: use absolute paths for every file named in messages to the operator, so links are clickable.

**A message to the operator answers "what do I need to know or do", in plain English, and nothing else.**
This covers every channel an agent writes for the operator to read: a chief-of-staff reply, a Hal email, a heartbeat message, a pull request body.
Lead with the verdict.
Then list the items that need the operator, each as what happened, why it matters and what to do.
Then say what changed since the last message, and close with one line on whether the agent could do its job.
The agent's own working state stays with the agent: entity ids, sensor values, coverage codes, report hashes, per-candidate rows and hedges about what has not been proven belong in its ledger or log, where triage starts.
Turn a value into its meaning before it leaves: "replace the monstera sensor battery", not "value=0.0, freshness=unknown".
Unfinished analysis is not a fact about the estate and does not appear until the agent has a view.
A quiet day is a verdict and two lines.
Plain English throughout: no jargon, no codes, no invented terms.
Operator ruling, 2026-10-17, after the first Hal morning email arrived as 84 lines of diagnostics with the summary at the bottom: the operator read it as unusable, and the fault was a class of message, not one layout.

Operator ruling, 2026-11-11. Hal owns its profile. An explicit reply authorizes only the requested action.
The operator also authorizes automatic updates on the standing allowlist when every condition on the entry is met.
See [the reply contract](hal-daily-check.md).

## Publication to third parties

**Nothing ships in the operator's name without explicit approval.**
Upstream pull requests, issues on third-party trackers, pushes to public forks, and comments on other people's repositories are all publicly attributed to the operator.
Prepare the work locally — branches, commits, drafted PR and issue text — and present it for review; the operator says when each item is published, one item at a time.
Merging pull requests in this repo when asked is fine: the gate is third-party visibility, not git mechanics.
Publishing to the operator's own repositories has standing approval under the 2026-12-12 rulings in `AGENTS.md`.

## Documentation rules

**Operator ruling, 2026-12-19. Document the decision and the lookup.**
Keep the design, reasons, procedures, hazards and incidents that explain a constraint.
For a count, version, UI setting, rollout result or ticket state, give the command or screen that answers the question.
Keep a repository-defined limit when its rationale matters and point to the setting that enforces it.

**Operator ruling, 2026-12-19. An agent owns its live profile.**
Document the operator's authority, expected interactions, managed infrastructure and recovery boundaries.
For agent-owned scripts, plugins, skills, persona, jobs, memory and configuration, consult the profile on the Hermes VM at `~/.hermes/profiles/<profile>/` or `~/.hermes/` for the default.
The operator maintains host infrastructure, the reviewer image, all four plugins and the shared reader skill baseline in `hermes-vm/`.
The plugins are Hal's daily tools and email adapter, the reader broker and the reviewer tooling request.
Treat copies of agent-owned material, including persona excerpts, as dated snapshots for review or recovery.
Use `git log -1 --format=%cs -- <path>` for the repository revision date and the capture record for the observation date.
A commit date alone cannot prove when a live file was copied.
Check the live owner and preserve newer work before proposing a restore.

**Documentation, not agent memories.**
Do not record repo, cluster, or account state in an agent's private memory system — that hides operational knowledge from the operator, from other agents, and from review.
Keep durable operational knowledge in `docs/` or `AGENTS.md` where the operator can review it.
This applies to facts about adjacent infrastructure the repo touches (VMs, DNS, Cloudflare account state), not just the manifests themselves.
It covers the operator's working-style preferences and process rulings too: how the operator wants agents to work is never a private-memory entry, it belongs in `AGENTS.md`, where every session reads it.
Restated on 2026-09-02 after an agent wrote a preference into its memory store despite this rule.

Documentation belongs in `docs/`, **referenced** from `AGENTS.md` rather than included in it.
When you learn something operational, write it into the relevant `docs/` file and add a pointer in `AGENTS.md` only if it changes how an agent edits the repo.
`AGENTS.md` must stay under 30,000 bytes: the Codex harness loads only the first 32,768 bytes of it, and on 2026-12-19 it had grown to 67,448 bytes, so Codex agents never saw its second half.

**Leave the whole file better than you found it.**
When you edit a document, run a prose-quality pass over all of it, not only the lines you changed.
Pass that instruction on to any subagent you give documentation work.

**Markdown is not hard-wrapped** (operator ruling, 2026-08-27).
Write one line per sentence, or per paragraph where a paragraph is one thought; let the editor wrap it.
A sentence then owns a line in every diff, so a one-word change shows as a one-line change instead of reflowing the paragraph around it.
This holds for every `.md` file in the repo, `AGENTS.md` included: the whole corpus was reflowed on 2026-08-28, so a hard-wrapped paragraph now reads as a regression.
The exception is **files that ship to a machine and are read with `cat` or `less`** — apt configuration, systemd units, shell scripts and their comments — which keep the roughly 80-column wrapping they have, because no editor wraps them where they are read.
No Markdown file is in that set.
GitHub pull request bodies and comments are the other exception: one line per paragraph there, because GitHub renders a hard line break as a break.

## Rulings for the Home Assistant voice assistant

Operator rulings from the work that replaced the family's Alexa devices with reflashed Echo speakers (TECHO5 firmware, Home Assistant Assist, Claude as the conversation agent), December 2026.
The goal behind all of them is family acceptance: the speakers should behave as the family expects Alexa to behave.

- **Saving Claude's conversation settings in Home Assistant needs no approval and no question** (2026-12-22).
  The save sends the home's coordinates to Anthropic again; the integration exists to be used, so do not raise it.
- **Use prior art before building.**
  Check what TECHO5, competing projects and forums already provide.
  Where a TECHO5 automation clashes with one of ours, take the useful parts of theirs into ours.
- **Phrasings that a family member treats as the same request must behave the same.**
- **A workaround for one faulty device stays on that device.**
- **Fix the cause, in general form, and keep it simple.**
  Do not build a fix for one phrase or one symptom, and do not over-fit to one failure.
- **"Lights" means the room's main lights only, and toggles them.**
  Voice commands leave the bedside lights alone.
  The kitchen under-cabinet light and the dining room cupboard lights count as main lights.
- **Drop In connects automatically only in shared rooms.**
  A bedroom rings and waits for someone in that room to answer; nothing may open a bedroom microphone unanswered.
- **A scheduled capture of voice invocations runs under `/data/voice-set` on the Home Assistant machine because Home Assistant purges run details.**
  The script deliberately stays out of this repository.
  Read `/data/voice-set/index.py` for what it records, when it runs and how to query it.
- **Voice recordings stay in the house.**
  The builder may listen to clips to settle a disputed transcript.
  Commit no recording or transcript to this repository.
- **A test that makes the speakers sound needs the operator's word first.**
- **When Codex's own approval check blocks a step, tell the operator.**
  The operator then instructs Codex directly; do not work around the block.

## Herdr commands

Run these commands from a Herdr-managed pane, where `HERDR_ENV=1`.
Use `herdr --help`, `herdr agent` and `herdr pane` for the installed command syntax.
Replace the example absolute paths with the current plan directory.

| Command | Use |
|---|---|
| `herdr agent list` | Find harness types, current agent names, pane IDs and states. |
| `herdr agent prompt <reviewer-pane-id-or-name> "Review /absolute/checkout/.superpowers/sdd/<plan>/report.md; range BASE..HEAD; brief /absolute/checkout/.superpowers/sdd/<plan>/brief.md"` | Builder sends the review handover directly. |
| `herdr agent prompt <builder-pane-id-or-name> "Review: /absolute/checkout/.superpowers/sdd/<plan>/review.md; verdict: CLEAN"` | Reviewer returns its verdict directly. |
| `herdr agent wait <reviewer-pane-id-or-name> --timeout 60000` | Wait for a settled agent state. |
| `herdr agent read <reviewer-pane-id-or-name> --source recent-unwrapped --lines 40` | Inspect progress or a question dialog. |
| `herdr pane run <pane-id> "<answer>"` | Send answer text and Enter to an inspected question dialog. |

Use `pane run` for a question dialog only when the operator has supplied or authorized the answer.
The pane command sends raw terminal input; it does not validate the question or the answer.
`herdr agent prompt` refuses an agent waiting at a question or approval dialog with `agent_blocked`.
A selection dialog may need `herdr agent send-keys <pane-id-or-name> <key>` instead of text.
Use `agent prompt` for normal handovers.

On 2026-09-20, `reviewer` was already taken server-wide, so this team's reviewer used `k8s-reviewer`.

A standalone `herdr agent wait` can return the pre-prompt idle state when called within seconds of the prompt.
That response does not prove the new review finished.
Check for activity after submission and a verdict file for the requested commit range.
The installed CLI's `agent prompt --wait` observes activity before accepting a settled state.
