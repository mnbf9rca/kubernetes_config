#!/usr/bin/env python3
"""Assert no ping body or heartbeat message is built from a command's output.

WHY THIS EXISTS
---------------
There are two destinations and one rule set. A healthchecks.io **body** leaves
the estate: it is a third-party SaaS, the body is stored in their object storage
and stays there until the ping log rotates. An uptime-kuma **heartbeat message**
stays on the operator's own VPS, but it is still written to a database, still
repeated on every run, and still read verbatim into every notification that
monitor sends. So an `emit` call is a line in a public file either way, and the
rule that keeps it safe is in the spec as section 9.2:

    NEVER BUILD ONE FROM A COMMAND'S OUTPUT.

Nine routine heartbeats moved from healthchecks.io to kuma push monitors on
2026-08-26; two restic jobs still ping healthchecks.io. This check does not care
which. It recognises a sink by FUNCTION NAME and never by destination host,
which is exactly why the sinks kept their names through that migration --
renaming one is the single edit that would silently drop a file out of coverage.

healthchecks.io's own documentation teaches the opposite (`m=$(certbot renew
2>&1); curl --data-raw "$m" ...`) and for this estate that pattern leaks:

  - `restic` error messages quote the repository URL;
  - `kubectl exec` into the influxdb pod returns a stream produced by scripts
    that pass the InfluxDB OPERATOR token on argv (influx-native-backup.sh:21,
    influx-export-lp.sh:36), so anything echoing argv puts that token in a body,
    repeated nightly;
  - `wget`/`curl` errors quote the full URL, which is the reporting credential
    either way -- a healthchecks.io ping UUID, or a kuma push token as the last
    path segment of PUSH_URL;
  - and none of it is bounded. The 200-character cut kuma applies to a `msg` is
    not a bound in this sense: a truncated secret is still a disclosed secret.

The obvious enforcement - "grep every emit for a `$(` in review" - is defeated
by one intermediate assignment:

    M=$(restic backup /data 2>&1); emit "error=$M"

which passes that grep cleanly and posts the repository URL to a third party.
So this check refuses BOTH: command substitution inside a sink argument, AND a
sink argument naming any variable known to hold captured output or a credential.

THE RULE
--------
A body sink (`emit`, `say_err`, `fatal` in shell; `hc_emit`, `hc_summary` in
Python) may only be called with:

  * literal text, and
  * variables the script itself computed - a count, an age, a byte size, a path
    built from a literal glob, or a classified verdict from a fixed enum.

Arithmetic expansion `$(( ... ))` is fine and is stripped before scanning: it
cannot run a command.

This is not a proof. Human review still reads spec section 9. It catches the
three vectors an adversarial review actually found, which a grep did not.

Usage:
  scripts/check-ping-bodies.py [dir ...]     default: the cluster trees

Exit status:
  0  every sink call is clean
  1  at least one is not (each reported as `path:line: reason`)
  2  the check itself could not run (a required target file missing, the
     Makefile unreadable, a scan directory that is not a directory)
"""
import ast
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKEFILE = os.path.join(REPO_ROOT, "Makefile")

SCAN_ROOTS = ("homelab", "vps", "hermes-vm")
TEXT_SUFFIXES = (".sh", ".yaml", ".yml")
PY_SUFFIXES = (".py",)

# Files that MUST exist and MUST be scanned. If one is renamed or moved out of a
# scanned root, this check would silently stop covering it - and "I could not
# look" must never be reported as "I looked and everything is fine". Same
# reasoning as the VPS backup gate applies to a `find` that errors.
REQUIRED_TARGETS = (
    "homelab/backup/restic-cronjob.yaml",
    "homelab/backup/scripts/hermes-pull.sh",
    "homelab/health/scripts/influx-backup.sh",
    "homelab/health/scripts/ingest-freshness.sh",
    "homelab/health/scripts/cloudflare-analytics-ingest.py",
    "homelab/health/scripts/withings-ingest.py",
    "homelab/ops/scripts/update-watch.py",
    "homelab/ops/scripts/keel-fresh.sh",
    "homelab/hindsight/scripts/hindsight-pg-dump.sh",
    "homelab/workloads/scripts/netdisco-pg-dump.sh",
    "homelab/hindsight/scripts/hindsight-canary.sh",
    "vps/backup/scripts/restic-backup.sh",
    "hermes-vm/scripts/hermes-app-alive.sh",
    "hermes-vm/scripts/hermes-sandbox-refresh.sh",
    "vps/ops/scripts/keel-fresh.sh",
)

# Shell/YAML sinks. `say_err` and `fatal` are checked too because they FEED
# `emit`: one sink per diagnostic is the convention (spec 7.2), so the argument
# that reaches the pod log is the same string that leaves the pod.
SHELL_SINKS = ("emit", "say_err", "fatal")

# Python sinks.
PY_SINKS = ("hc_emit", "hc_summary")

# Variables that hold captured output, a credential, or something spec 9.1
# forbids outright. Checked in every reference form VAR_REF knows - bare
# `$NAME`, `${NAME}`, and each parameter expansion built on it. The envsubst
# allowlists are added to this at run time.
DENY_VARS = (
    # ping UUIDs and push URLs - a write credential, and in scope in every one
    # of these scripts. PUSH_URL is the uptime-kuma form: the monitor's token is
    # the last path segment, so emitting the URL emits the token. It is listed
    # by name because the SUSPICIOUS_NAME shape rule does not match it.
    "HC_UUID", "HC_APPLE", "HC_GARMIN", "PUSH_URL",
    # captured command output
    "OUT", "BODY", "RESP", "OUTPUT", "STDERR",
    # credentials read from a Secret into a differently-named variable
    "TOKEN", "PASSWORD", "SECRET", "KEY",
    # spec 9.3: pod names are excluded with no exceptions
    "POD",
)

# An exact-name list derives from nothing and rots: `TOKEN` above does not match
# `$INFLUX_TOKEN`, `$CF_API_TOKEN` or `$PGPASSWORD`, and the health namespace
# already uses all three names in its Python job. So names are ALSO refused by
# SHAPE, which is a rule rather than an enumeration of today's variables. A false
# positive costs one `untaint` comment with a written reason - the same price
# every other gated value in these scripts already pays.
SUSPICIOUS_NAME = re.compile(
    r"^[A-Za-z0-9_]*(?:TOKEN|PASSWORD|PASSWD|SECRET|APIKEY|CREDENTIALS?|UUID)$"
    r"|^[A-Za-z0-9_]*_(?:KEY|PW)$", re.IGNORECASE)

# Python: names a sink argument may reference. Adding one is a deliberate review
# act - it asserts that the value is a count, a timestamp, an age, or a
# classified verdict, and never a response body or an exception message.
#
# `warnings` USED TO BE ON THIS LIST AND MUST NOT GO BACK. Its elements are
# formatted strings that splice in `zone_tag`, a zone ID from the Cloudflare
# zone listing - the one value spec 9.1 names as "the one that nearly shipped". The
# allowlist admits a NAME, not a subexpression, so `warnings[0]` and `warnings`
# both passed while only `len(warnings)` was ever intended. The count is bound to
# `truncated` at the call site instead, and an int cannot carry a zone ID.
PY_VALUE_ALLOWLIST = frozenset({
    "chunks_done", "MAX_CHUNKS", "RETENTION_HOURS",
    "rows_total", "series_total",
    "watermark", "start", "now", "committed_through",
    "g_start", "g_end", "missing_hours", "gap_marker",
    "truncated", "rc", "lag_minutes",
    # cloudflare-analytics-ingest.py since the zones were enumerated from the
    # API (2026-10-20): three ints bound at the emit site to len() of a list
    # the script built or to a counter it kept. The lists themselves hold zone
    # NAMES - hostnames, remote-controlled text - and are deliberately not
    # listed, so `zones[0]` and `gaps[0]` stay refused.
    "zone_count", "behind", "gap_zones",
    # homelab/ops/scripts/update-watch.py. Every name below is bound at the
    # emit site to `int(...)` of a value the script derived, or to a member of
    # that script's VERDICTS enum. Nothing GitHub sent can reach any of them —
    # remote titles are unvalidated text and are deliberately never emitted.
    "verdict",          # a member of VERDICTS, a fixed enum in the source
    "dash_age_days",    # int(): whole days since the Dependency Dashboard moved
    "config_issues",    # int(): count of renovate[bot] config-error issues
    # int(): how many failed package lookups the Dependency Dashboard reports.
    # The dependency-lookup warning block NAMES the packages and those names
    # are remote text; only the count is emitted, and the lines themselves go
    # to the pod log through `log`, which is not a sink.
    "lookup_failures",
    "http",             # int(): the HTTP status code of the one GitHub call
    "run_epoch",        # int(): this run's own Unix timestamp
    # The two module-level int constants the body quotes back, so an alert says
    # which threshold it was judged against. Both are literals in the source,
    # decided at edit time; neither is derived from anything GitHub sent.
    # Emitted as `renovate_alive_max_days=` and `pr_age_red_days=` respectively
    # -- the BODY KEY differs from the name, and it is the NAME that must be
    # listed.
    "RENOVATE_ALIVE_MAX_DAYS",
    "PR_AGE_RED_DAYS",
    # Bound to `next_action_for(verdict)`, which returns a value from that
    # script's NEXT_ACTIONS map: a fixed literal per verdict, chosen at edit
    # time, with a literal fallback. A verdict is itself a member of a fixed
    # enum, so the only thing run time decides is WHICH literal — the same
    # "verdict from a fixed enum" shape this rule already permits. If that map
    # ever gains a formatted string, this entry must come back off the list.
    "next_action",
    # homelab/health/scripts/withings-ingest.py. Two counters bound to len()
    # of a list the script built, and STAGE, a one-element list holding a
    # member of that script's STAGES enum -- the same "verdict from a fixed
    # enum" shape as `verdict` and `next_action` above. Nothing Withings or
    # InfluxDB sent can reach any of them: a response body goes to `log`, which
    # is not a sink.
    "groups_total", "points_written", "STAGE",
    # homelab/health/scripts/cloudflare-analytics-ingest.py: the beacon
    # stream's state, assigned only the literals ok, behind and failed.
    "beacon_state",
})

# Python: calls a sink argument may make. `iso` formats a datetime; `len`, `int`
# and `str` are shape-preserving. `type` is allowed ONLY as `type(x).__name__`,
# enforced separately below - the class name of an exception is safe, its repr
# is not, because the exception in hand may be a QueryFailed carrying a zone tag
# or up to 800 bytes of raw response.
PY_CALL_ALLOWLIST = frozenset({"iso", "len", "int", "str", "type"})

ARITH = re.compile(r"\$\(\([^()]*\)\)")
# `NAME=` in command position, taking the rest of the line as the right-hand
# side. Deliberately over-approximate: a false taint costs one `untaint` comment
# with a written reason, a missed taint costs a secret.
ASSIGN = re.compile(r"(?:^|[;&|(]|\s)([A-Za-z_][A-Za-z0-9_]*)=(?P<rhs>\S.*)$")
READ_INTO = re.compile(r"(?:^|[;&|(]|\s)read\s+(?P<names>(?:-\w+\s+)*[A-Za-z_].*)$")
UNTAINT = re.compile(
    r"#\s*check-ping-bodies:\s*untaint\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?P<why>\S.*)$")
COMMENT_ONLY = re.compile(r"^\s*(#|//)")
# A sink name in COMMAND POSITION: start of line, or after ; && || { ( or a pipe.
SINK_CALL_TMPL = (r"(?:^|[;&|{(]|\|\||\b(?:do|then|else)\s)"
                  r"\s*(%s)\s+(?P<arg>\S.*)$")
SINK_DEF_TMPL = r"^\s*(?:%s)\s*\(\s*\)"


# Every variable reference, so each name can be judged on its own rather than
# matched against one giant precompiled alternation.
#
# The brace alternative deliberately stops at the NAME and does not require the
# closing `}`. `${NAME}` is only the simplest of the parameter expansions, and
# every other form puts an operator between the name and the brace:
# `${NAME:-default}`, `${NAME:=x}`, `${NAME:?x}`, `${NAME:+x}`, `${NAME#p}`,
# `${NAME%s}`, `${NAME/a/b}`, `${NAME^^}`, `${NAME,,}`, `${NAME:0:8}`,
# `${NAME[0]}`. Requiring the brace - as this pattern did until PR #37 - meant
# `emit "u=${HC_UUID:-}"` matched NEITHER alternative (`${` is not `$` followed
# by a letter) and posted the ping URL to a third party through a guard that
# reported OK. `[#!]?` covers the two forms that put a sigil BEFORE the name,
# `${#NAME}` (length) and `${!NAME}` (indirect).
#
# Stopping at the name also makes nesting work by accident rather than by
# design: the match for `${A:-${HC_UUID}}` ends after `${A`, so the scan resumes
# inside the operand and finds `${HC_UUID` on the next iteration.
VAR_REF = re.compile(
    r"\$\{[#!]?([A-Za-z_][A-Za-z0-9_]*)"
    r"|\$([A-Za-z_][A-Za-z0-9_]*)")


def referenced_names(text):
    """Every variable name `text` references, in order, without duplicates."""
    seen, names = set(), []
    for match in VAR_REF.finditer(text):
        name = match.group(1) or match.group(2)
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _names_any(text, names):
    """True if `text` references any of `names`."""
    return any(name in names for name in referenced_names(text))


class CheckUnrunnable(Exception):
    """The check could not run at all. Given its own exit code (2)."""


def read_makefile_vars(path):
    """Return {name: value} for the Makefile's simple assignments."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise CheckUnrunnable("cannot read %s: %s" % (path, exc))
    text = re.sub(r"\\\n\s*", " ", text)
    assignment = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:?\??=\s*(.*)$")
    variables = {}
    for line in text.splitlines():
        if line.startswith("\t") or line.lstrip().startswith("#"):
            continue
        match = assignment.match(line)
        if match:
            variables[match.group(1)] = match.group(2).strip()
    return variables


def expand(name, variables, seen=None):
    seen = seen or set()
    if name in seen:
        raise CheckUnrunnable("recursive Makefile variable %s" % name)
    if name not in variables:
        raise CheckUnrunnable(
            "%s is not defined in %s - this check cannot be trusted until it is"
            % (name, MAKEFILE))
    seen = seen | {name}

    def replace(match):
        return expand(match.group(1) or match.group(2), variables, seen)

    return re.sub(
        r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
        replace, variables[name])


def denied_names():
    """DENY_VARS plus both envsubst allowlists."""
    variables = read_makefile_vars(MAKEFILE)
    names = set(DENY_VARS)
    for list_name in ("ENVSUBST_VAR_NAMES", "VPS_ENVSUBST_VAR_NAMES"):
        entries = expand(list_name, variables).split()
        if not entries:
            raise CheckUnrunnable("%s resolved to an empty list" % list_name)
        names.update(entries)
    return sorted(names)


# A redirection into the body file. `emit` is the only writer; anything else is
# the one-line evasion this whole check exists to close, wearing a different hat.
BODY_WRITE = re.compile(r'>>?\s*"?\$\{?HC_BODY')
BODY_WRITER_DEF = re.compile(r"^\s*(?:emit|hc_reset)\s*\(\s*\)")


def denied_reason(name, names):
    """Why this variable name may not appear in a sink argument, or None."""
    if name in names:
        return "holds captured output or a credential"
    if SUSPICIOUS_NAME.search(name):
        return ("its NAME says it holds a credential (matched the shape rule in "
                "check-ping-bodies.py)")
    return None


def scan_text(path, lines, denied):
    """Yield (line_number, reason) for every unsafe shell/YAML sink call.

    Tracks TAINT within the file: a variable assigned from a command
    substitution, from a backtick, from `read`, or from another tainted
    variable, is itself tainted, and naming a tainted variable in a sink
    argument is refused. That closes the hole a plain `$(`-grep leaves open:

        M=$(restic backup /data 2>&1); emit "error=$M"

    To clear a taint, write the marker comment on its own line, WITH A REASON:

        # check-ping-bodies: untaint _zs - gated to digits by the case above

    LIMITATIONS, stated rather than hidden. This is a mechanism, not a proof;
    human review still reads spec section 9.

      * Positional parameters are not tracked, so a tainted value passed into a
        function and emitted as `$1` is not caught:

            M=$(restic snapshots); wrap() { say_err "restic: $1"; }; wrap "$M"

        In this estate every such `$1` is a resolved artifact path or a label,
        which spec section 9.3 accepts. Do not add a wrapper around a sink.
      * An `untaint` marker clears the name FORWARD to the end of the file, not
        just for the following line. That is load-bearing today - the `_zs` and
        `_md` markers sit at a failure arm and clear a name emitted further down,
        after a digits gate - but it means a LATER emit of the same name, from a
        different capture, is silent. Reuse of a variable name after a marker is
        the thing to look at in review.
      * The pass runs FORWARD, one line at a time, so a sink call inside a
        function defined ABOVE a later assignment is judged before that
        assignment taints the name. An exit handler is the shape that hits
        this: hermes-vm/scripts/hermes-app-alive.sh defines `on_exit` above
        `main` and emits its whole report body from there, while `WEBAPP_HTTP`
        is assigned from a command substitution further down, inside `main`.
        That emit is never inspected against that taint.

        WHAT THAT MEANS FOR MARKERS, said plainly so nobody reads one as
        evidence: an `untaint` marker placed below such a handler clears a name
        the handler's emit never saw. It proves nothing about that emit, and a
        reviewer who finds one there has learned nothing from it. What makes
        those particular values safe is the script's own construction - a
        verdict from a fixed enumeration, a count derived from a literal list,
        or an HTTP status code gated to digits at the point of assignment -
        which is a human-review property under spec section 9, not something
        this guard establishes. Do not add a marker in that position expecting
        it to carry weight, and do not delete one expecting the guard to catch
        what it was standing in for.
      * Files are chosen by extension, not by being a `configMapGenerator` input,
        so a generator input with no extension is not scanned. REQUIRED_TARGETS
        names every one that exists today; a new one needs adding there.
    """
    call = re.compile(SINK_CALL_TMPL % "|".join(SHELL_SINKS))
    definition = re.compile(SINK_DEF_TMPL % "|".join(SHELL_SINKS))
    tainted = set()
    for number, line in enumerate(lines, 1):
        clean = ARITH.sub("", line)
        untaint = UNTAINT.search(clean)
        if untaint:
            # Clear ONE name. Deliberately NOT `continue`: a marker used to skip
            # the whole line, so `emit "g=$(cat /etc/passwd)"  # ... untaint ZZZ`
            # disabled the command-substitution check and the credential check
            # too, and the name it "cleared" did not have to exist. A marker
            # exempts a variable, never a line.
            tainted.discard(untaint.group(1))
        if COMMENT_ONLY.match(line):
            continue
        if BODY_WRITE.search(line) and not BODY_WRITER_DEF.match(line):
            yield number, ("writes to $HC_BODY directly - only `emit` may, so "
                           "that one function decides what a third party sees")
        if not definition.match(line):
            for assign in ASSIGN.finditer(clean):
                rhs = assign.group("rhs")
                if "$(" in rhs or "`" in rhs or _names_any(rhs, tainted):
                    tainted.add(assign.group(1))
            reader = READ_INTO.search(clean)
            if reader:
                # Stop at the end of the `read` command; `while read -r x; do
                # emit ...` must not taint `do` and `emit` as well as `x`.
                names = re.split(r"[;&|<>]", reader.group("names"))[0]
                for name in names.split():
                    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                        tainted.add(name)
        if definition.match(line):
            continue
        match = call.search(line)
        if not match:
            continue
        arg = ARITH.sub("", match.group("arg"))
        names = referenced_names(arg)
        for name in names:
            if name in tainted:
                yield number, ("$%s in a %s argument holds captured output "
                               "(assigned from a command substitution, a "
                               "backtick or `read` earlier in this file). "
                               "Emit a value the script computed, or clear it "
                               "with a `# check-ping-bodies: untaint %s "
                               "<reason>` line."
                               % (name, match.group(1), name))
        if "$(" in arg:
            yield number, "command substitution in a %s argument" % match.group(1)
        if "`" in arg:
            yield number, "backtick substitution in a %s argument" % match.group(1)
        for name in names:
            reason = denied_reason(name, denied)
            if reason:
                yield number, ("$%s in a %s argument - %s"
                               % (name, match.group(1), reason))


def _py_reason(node):
    """None if this expression is a safe sink argument, else why not.

    `type(exc).__name__` is the one shape that may name an out-of-allowlist
    variable. An exception's CLASS NAME is safe; its `repr` is not, because the
    exception in hand may be a QueryFailed whose message splices in `zone_tag`
    (from the Cloudflare zone listing) or up to 800 bytes of raw response body.
    """
    permitted = set()
    for child in ast.walk(node):
        if (isinstance(child, ast.Attribute) and child.attr == "__name__"
                and isinstance(child.value, ast.Call)
                and isinstance(child.value.func, ast.Name)
                and child.value.func.id == "type"
                and len(child.value.args) == 1
                and isinstance(child.value.args[0], ast.Name)):
            permitted.add(id(child.value.args[0]))
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name) and func.id in PY_CALL_ALLOWLIST:
                continue
            return "call to %s is not on the sink allowlist" % ast.unparse(func)
        if isinstance(child, ast.Attribute):
            if child.attr == "__name__":
                continue
            return "attribute .%s is not on the sink allowlist" % child.attr
        if isinstance(child, ast.Name):
            if id(child) in permitted:
                continue
            if child.id in PY_VALUE_ALLOWLIST or child.id in PY_CALL_ALLOWLIST:
                continue
            return ("name %r is not on the sink value allowlist in "
                    "check-ping-bodies.py" % child.id)
        if isinstance(child, ast.JoinedStr):
            return "f-string in a sink argument"
    return None


def scan_python(path, source):
    """Yield (line_number, reason) for every unsafe Python sink call."""
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise CheckUnrunnable("cannot parse %s: %s" % (path, exc))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id in PY_SINKS):
            continue
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            reason = _py_reason(arg)
            if reason:
                yield node.lineno, "%s(): %s" % (func.id, reason)


def files_to_scan(roots):
    for root in roots:
        base = root if os.path.isabs(root) else os.path.join(REPO_ROOT, root)
        if not os.path.isdir(base):
            raise CheckUnrunnable("not a directory: %s" % base)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d not in (".git", "__pycache__")]
            for filename in sorted(filenames):
                if filename.endswith(TEXT_SUFFIXES + PY_SUFFIXES):
                    yield os.path.join(dirpath, filename)


def assert_targets_present(roots):
    """Every REQUIRED_TARGET under a scanned root must exist."""
    for target in REQUIRED_TARGETS:
        if not any(target.startswith(r.rstrip("/") + "/") for r in roots):
            continue
        full = os.path.join(REPO_ROOT, target)
        if not os.path.isfile(full):
            raise CheckUnrunnable(
                "required target is missing: %s - if it moved, update "
                "REQUIRED_TARGETS in scripts/check-ping-bodies.py in the same "
                "commit, or this check silently stops covering it" % target)


def main(argv):
    roots = argv[1:] or list(SCAN_ROOTS)
    try:
        assert_targets_present(roots)
        denied = frozenset(denied_names())
        hits, scanned, calls = [], 0, 0
        call_re = re.compile(SINK_CALL_TMPL % "|".join(SHELL_SINKS))
        def_re = re.compile(SINK_DEF_TMPL % "|".join(SHELL_SINKS))
        for path in files_to_scan(roots):
            scanned += 1
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    source = handle.read()
            except OSError as exc:
                raise CheckUnrunnable("cannot read %s: %s" % (path, exc))
            rel = os.path.relpath(path, REPO_ROOT)
            if path.endswith(PY_SUFFIXES):
                for number, reason in scan_python(path, source):
                    hits.append((rel, number, reason))
                calls += sum(source.count("%s(" % s) for s in PY_SINKS)
            else:
                lines = source.splitlines()
                for number, reason in scan_text(path, lines, denied):
                    hits.append((rel, number, reason))
                for line in lines:
                    if not COMMENT_ONLY.match(line) and not def_re.match(line) \
                            and call_re.search(line):
                        calls += 1
    except CheckUnrunnable as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    if hits:
        print("Unsafe ping-body / heartbeat-message sink call(s):\n")
        for path, number, reason in hits:
            print("  %s:%d: %s" % (path, number, reason))
        print("\nA reported message travels with the alert, and a "
              "healthchecks.io body leaves the estate\nentirely. Never build one "
              "from a command's output: restic quotes the repository URL,\nthe "
              "exec'd influx scripts carry the operator token on argv, and a "
              "failing wget\nquotes the URL it was handed, which is the "
              "reporting credential - a ping UUID, or\na kuma push token as the "
              "last path segment of PUSH_URL.\n"
              "\nEmit a count, an age, a byte size, a path the script built from "
              "a literal\nglob, or a verdict from a fixed enum. See spec section "
              "9.2 and the header of\nscripts/check-ping-bodies.py.")
        return 1

    # READ THE CALL COUNT PER FILE, NOT IN AGGREGATE. Over the homelab tree it
    # went 153 -> 124 on 2026-08-26, when nine multi-line bodies collapsed into
    # one-line heartbeat messages, and 124 -> 129 as later fixes added sink calls
    # back. Those are history, not targets: the number moves whenever a runner
    # gains or loses a line, so re-run this rather than comparing against a
    # figure written down anywhere. What must never happen is a FILE losing its
    # last sink call, or dropping out of the scan entirely; REQUIRED_TARGETS
    # above catches the second half of that, and review catches the first.
    print("OK: %d file(s) under %s, %d ping-body sink call(s), none unsafe"
          % (scanned, ", ".join(roots), calls))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
