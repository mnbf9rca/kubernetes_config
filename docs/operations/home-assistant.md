# Home Assistant

## Agent access

Use the Home Assistant MCP connector for entity, automation and Assist lookups.
For files on the machine, use the Home Assistant SSH app through `ssh -o BatchMode=yes homeassistant.cynexia.net`.
For Hal, see [the native connection](hermes-vm.md#hals-home-assistant-connection) and [the daily check’s access rules](hal-daily-check.md#home-assistant-access-and-mounts).

## Voice assistant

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
- **A temperature question means the outdoor temperature unless it names a room or device** (2026-12-30).
- **Timer names only remind the family what each timer is for** (2026-12-30).
  The same request can produce different names.
- **Listen to the recordings before drawing conclusions about what the family said** (2026-12-30).
  Measurements help select clips. Listen for wake word fragments, clipped starts and missed requests.
  The builder may send recordings to [its own hosted model](agent-teams.md#model-access) for this work. Keep recordings in the house otherwise.
  Commit no recording or transcript to this repository.
- **A test that makes the speakers sound needs the operator's word first.**
- **When Codex's own approval check blocks a step, tell the operator.**
  The operator then instructs Codex directly; do not work around the block.

For local speech recognition, see [Wyoming speech servers](homelab.md#wyoming-speech-servers).
