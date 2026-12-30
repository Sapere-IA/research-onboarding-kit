#!/usr/bin/env python3
"""The record checks behind `scripts/check.sh record`.

Runs only the kit's own scripts, never project code, so it is safe everywhere,
including locally and in hooks. Every check runs; the output ends with a short
list of failures. Cross-platform: standard library only. On Windows without
bash, `python scripts/check_record.py` is `check.sh record`.

Checks:
  approvals     every <unit-dir>/approval.json is well formed, and the latest
                record per gate still matches the hashed text (the bar for
                `start`, Results and Verdict for `claim`).
  state         a card whose status needs a gate has its record: approved,
                launched, analyzed and done need `start`; done needs `claim`.
  modules       an experiment launched in this change has every module its card
                names `done`, with a current `start` record. (The status is
                written by the agent; `check.sh all` runs the tests in CI.)
  work          configs/<ID>*, launchers/<ID>* and results/<ID>/ exist only
                for experiments with a `start` record.
  scope         changed files belong to the approved scopes of the units they
                are attributed to (see below). A unit already `done` before the
                change can't cover new work without a new approval in it. A
                changed [review-only] path always needs an approved unit.
  frozen        scripts/check_frozen.py (frozen-artifact checksums; a missing
                gitignored artifact is a note, not a failure).
  registry      scripts/validate_registry.py (state file vs cards).
  placeholders  scripts/check_placeholders.py.
  protected     scripts/protected-paths.txt is valid and in step with
                CODEOWNERS and the Claude Code deny rules, where they exist.

Which unit a change belongs to:
  with a base (--base REF, $RDD_CHECK_BASE, or origin/$GITHUB_BASE_REF in CI):
      the files changed in BASE...HEAD plus uncommitted ones; the units named
      by `Unit: <id>` trailers in BASE..HEAD or, when no commit has one, the
      branch's unit (`<kind>/<id>-<slug>`). Authoritative.
  without a base (local): uncommitted files; the active units (experiments that
      are approved, launched or analyzed; approved modules that aren't done; any
      unit that became done since the last commit) and the branch's unit. A hint.
  Always: changed configs/<ID>*, launchers/<ID>* and results/<ID>/ files
  belong to experiment <ID>.
  Always allowed: each attributed unit's own directory, a module's test files
  (locked by its approval instead), experiments/registry.json,
  notebook/, decisions/ and review feedback files (*.feedback.md).

`--launch <ID>` runs only the `modules` check for one experiment, whatever its
status; block-unapproved-launch.sh uses it.

Exit codes (shared with the SDD kit): 0 pass, 1 a failure the agent can fix,
3 blocked on a human. When both occur, 3 wins and the exit-1 failures are still
listed. A crash of this script is exit 3: the checker is protected, so only a
human can fix it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # a stray __pycache__ would show up as an uncommitted change
sys.path.insert(0, str(Path(__file__).resolve().parent))
import approve  # noqa: E402  (shared hashing, sections and units)

ACTIVE = {"approved", "launched", "analyzed"}
NEEDS_START = {"approved", "launched", "analyzed", "done"}
RAN = {"launched", "analyzed", "done"}
ALWAYS_ALLOWED = ("experiments/registry.json", "notebook/**", "decisions/**")
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
REVIEW_ONLY = " [review-only]"
APPROVE_RULE = "Bash(*approve.py*)"

OUT_OF_SCOPE = (
    "Undo the out-of-scope edits by editing the files back, or, if the work "
    "needs them, stop and ask the researcher to re-approve the unit with a wider "
    "scope. Never widen a scope yourself."
)


class Report:
    def __init__(self) -> None:
        self.failures: list[tuple[int, str, str]] = []
        self.notes: list[str] = []

    def fail(self, code: int, check: str, message: str) -> None:
        self.failures.append((code, check, message))

    def note(self, message: str) -> None:
        self.notes.append(message)

    def exit_code(self) -> int:
        codes = {c for c, _, _ in self.failures}
        return 3 if 3 in codes else (1 if codes else 0)


# ---------------------------------------------------------------- patterns


def compile_pattern(pattern: str) -> re.Pattern:
    """The shared subset: `*` within a segment, trailing `/**`, root-anchored."""
    p = pattern.strip().lstrip("/")
    tail = p.endswith("/**")
    body = p[:-3] if tail else p
    rx = "".join("[^/]*" if c == "*" else re.escape(c) for c in body)
    return re.compile("^" + rx + ("(/.*)?" if tail else "") + "$")


def matches(patterns: list[str], path: str) -> bool:
    return any(compile_pattern(p).match(path) for p in patterns)


def always_allowed(path: str) -> bool:
    return matches(list(ALWAYS_ALLOWED), path) or path.endswith(".feedback.md")


# ---------------------------------------------------------------- units


def find_units(root: Path) -> dict[str, tuple[str, Path, Path]]:
    """id -> (type, unit_dir, bar_file), for every unit dir with a bar or a record."""
    units: dict[str, tuple[str, Path, Path]] = {}
    for kind, parent, bar_name in (("experiment", "experiments", "card.md"), ("module", "specs", "spec.md")):
        base = root / parent
        if not base.is_dir():
            continue
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            if (d / bar_name).is_file() or (d / "approval.json").is_file():
                units[d.name] = (kind, d, d / bar_name)
    return units


def card_status(root: Path, bar: Path, registry: dict[str, str]) -> str:
    """The registry status, else the card frontmatter's."""
    uid = bar.parent.name
    if uid in registry:
        return registry[uid]
    return file_status(bar)


def file_status(path: Path) -> str:
    try:
        return frontmatter_status(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return ""


def frontmatter_status(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if line.split(":", 1)[0].strip() == "status":
                return line.split(":", 1)[1].strip().strip("'\"")
    return ""


def load_registry(root: Path) -> dict[str, str]:
    try:
        data = json.loads((root / "experiments" / "registry.json").read_text(encoding="utf-8"))
        return {str(e.get("id")): str(e.get("status", "")) for e in data.get("experiments", []) if isinstance(e, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def unit_paths(uid: str) -> list[str]:
    """Paths that belong to an experiment by name (the path tier)."""
    return [f"configs/{uid}*", f"launchers/{uid}*", f"results/{uid}/**"]


# ---------------------------------------------------------------- records


def validate_record(rec: object, uid: str, kind: str) -> str | None:
    """A reason the record is malformed, or None."""
    if not isinstance(rec, dict):
        return "a record is not an object"
    if rec.get("kind") not in ("human", "pre-authorized"):
        return f"kind must be 'human' or 'pre-authorized', not {rec.get('kind')!r}"
    if rec.get("unit") != uid:
        return f"unit is {rec.get('unit')!r}, but the record is in {uid}/"
    gates = rec.get("gate")
    allowed = {"start", "claim"} if kind == "experiment" else {"start"}
    if not isinstance(gates, list) or not gates or not set(gates) <= allowed:
        return f"gate must be a non-empty list of {sorted(allowed)}, not {gates!r}"
    hashes = rec.get("hashes")
    if not isinstance(hashes, dict) or not hashes or not all(isinstance(v, str) for v in hashes.values()):
        return "hashes must be a non-empty object of strings"
    scope = rec.get("scope")
    if not isinstance(scope, list) or not all(isinstance(s, str) for s in scope):
        return "scope must be a list of path patterns"
    try:
        for s in scope:
            if approve.validate_pattern(s) != s:
                return f"scope pattern {s!r} must start with '/'"
    except approve.Refusal as exc:
        return str(exc)
    return None


def stale_hashes(root: Path, kind: str, bar: Path, rec: dict) -> list[str]:
    """What no longer matches the record. The whole key set counts: a missing or
    extra key is a changed bar too."""
    claim = rec["gate"] == ["claim"]
    try:
        now, _ = approve.bar_hashes(root, kind, bar, claim=claim)
    except approve.Refusal as exc:
        return [str(exc)]
    then = rec["hashes"]
    return ([k for k in now if k in then and then[k] != now[k]]
            + [f"{k} (not in the record)" for k in now if k not in then]
            + [f"{k} (no longer there)" for k in then if k not in now])


def how_to_approve(uid: str, rec: dict | None, gate: str) -> str:
    if rec is not None and rec.get("kind") == "pre-authorized":
        return f"type `pre-authorize {uid}`, or run `python scripts/approve.py {uid} --kind pre-authorized`"
    if gate == "claim":
        return f"type `approve claim {uid}`, or run `python scripts/approve.py {uid} --gate claim`"
    return f"type `approve {uid}`, or run `python scripts/approve.py {uid}`"


def check_approvals(root: Path, units: dict, report: Report) -> dict[str, dict[str, dict]]:
    """Validate every approval.json; return id -> {gate: latest record}."""
    latest: dict[str, dict[str, dict]] = {}
    for uid, (kind, unit_dir, bar) in units.items():
        rel = unit_dir.relative_to(root).as_posix()
        path = unit_dir / "approval.json"
        latest[uid] = {}
        if not path.is_file():
            continue
        if not bar.is_file():
            report.fail(3, "approvals", f"{rel}/approval.json approves a unit whose {bar.name} is missing")
            continue
        try:
            records = approve.load_records(path)
        except approve.Refusal as exc:
            report.fail(3, "approvals", str(exc))
            continue
        bad = next((r for r in (validate_record(rec, uid, kind) for rec in records) if r), None)
        if bad:
            report.fail(3, "approvals", f"{rel}/approval.json: {bad}. Only the researcher fixes approval records")
            continue
        for rec in records:
            for gate in rec["gate"]:
                latest[uid][gate] = rec
        for gate, rec in sorted(latest[uid].items(), key=lambda kv: kv[0] != "start"):
            stale = stale_hashes(root, kind, bar, rec)
            if stale:
                report.fail(3, "approvals", (
                    f"{uid}: the text approved for `{gate}` by {rec.get('approver')} at {rec.get('approved_at')} "
                    f"has changed: {', '.join(stale)}. The researcher reviews it and approves again "
                    f"({how_to_approve(uid, rec, gate)}), with a dated decision entry saying why it changed"))
    return latest


def check_state(root: Path, units: dict, latest: dict, report: Report) -> None:
    registry = load_registry(root)
    for uid, (kind, unit_dir, bar) in units.items():
        if kind != "experiment" or not bar.is_file():
            continue
        status = card_status(root, bar, registry)
        if status in NEEDS_START and "start" not in latest[uid]:
            report.fail(3, "state", f"{uid} is '{status}' but has no `start` record: {how_to_approve(uid, None, 'start')}")
        if status == "done" and "claim" not in latest[uid]:
            report.fail(3, "state", f"{uid} is 'done' but its verdict has no `claim` record: {how_to_approve(uid, None, 'claim')}")


def check_work_on_disk(root: Path, units: dict, latest: dict, report: Report) -> set[str]:
    """Report experiments with work on disk but no start record; return their IDs."""
    flagged = set()
    for uid, (kind, _, _) in units.items():
        if kind != "experiment" or "start" in latest[uid]:
            continue
        found = sorted(
            p.relative_to(root).as_posix()
            for parent in ("configs", "launchers")
            if (root / parent).is_dir()
            for p in (root / parent).glob(f"{uid}*")
        )
        results = root / "results" / uid
        if results.is_dir() and any(results.iterdir()):
            found.append(f"results/{uid}/")
        if found:
            flagged.add(uid)
            report.fail(3, "work", f"{uid} has work but no `start` record ({', '.join(found)}): "
                                   f"{how_to_approve(uid, None, 'start')}")
    return flagged


# ---------------------------------------------------------------- git and scope


def git(root: Path, *args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return 127, ""
    return p.returncode, p.stdout


def resolve_base(cli: str | None) -> str | None:
    if cli:
        return cli
    if os.environ.get("RDD_CHECK_BASE"):
        return os.environ["RDD_CHECK_BASE"]
    if os.environ.get("GITHUB_BASE_REF"):
        return "origin/" + os.environ["GITHUB_BASE_REF"]
    return None


def uncommitted(root: Path) -> set[str]:
    _, out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    return {entry[3:] for entry in out.split("\0") if len(entry) > 3}


def branch_unit(branch: str, units: dict) -> str | None:
    """The unit of a branch named <kind>/<id>-<slug> (or <kind>/<id>)."""
    if "/" not in branch:
        return None
    tail = branch.split("/", 1)[1]
    hits = [u for u in units if tail == u or tail.startswith(u + "-")]
    return max(hits, key=len) if hits else None


class Before:
    """Unit states before the change: at the merge base, or the last commit."""

    def __init__(self, root: Path, base: str | None) -> None:
        self.root = root
        self.ref = "HEAD"
        if base:
            code, out = git(root, "merge-base", base, "HEAD")
            self.ref = out.strip() if code == 0 and out.strip() else base
        try:
            data = json.loads(self.show("experiments/registry.json") or "{}")
            self.registry = {str(e.get("id")): str(e.get("status", ""))
                             for e in data.get("experiments", []) if isinstance(e, dict)}
        except (ValueError, AttributeError, TypeError):
            self.registry = {}

    def show(self, rel: str) -> str | None:
        code, out = git(self.root, "show", f"{self.ref}:./{rel}")
        return out if code == 0 else None

    def status(self, uid: str, bar: Path) -> str:
        if uid in self.registry:
            return self.registry[uid]
        return frontmatter_status(self.show(bar.relative_to(self.root).as_posix()) or "")

    def finished(self, uid: str, unit: tuple[str, Path, Path]) -> bool:
        """Done before the change, and not approved again in it."""
        _, unit_dir, bar = unit
        if self.status(uid, bar) != "done":
            return False
        rel = (unit_dir / "approval.json").relative_to(self.root).as_posix()
        return count_starts(self.show(rel)) >= count_starts(read_or_none(unit_dir / "approval.json"))


def read_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def count_starts(text: str | None) -> int:
    try:
        records = json.loads(text or "[]")
    except ValueError:
        return 0
    if not isinstance(records, list):
        return 0
    return sum(1 for r in records if isinstance(r, dict) and "start" in (r.get("gate") or []))


def module_problems(root: Path, units: dict, latest: dict, uid: str) -> list[tuple[int, str]]:
    """Why the modules named in a card aren't ready for a launch."""
    try:
        names = approve.card_modules(approve.read_text(units[uid][2]))
    except (approve.Refusal, OSError) as exc:
        return [(3, f"{uid}: {exc}")]
    out = []
    for name in names:
        if name not in units or units[name][0] != "module" or not units[name][2].is_file():
            out.append((1, f"{uid} depends on module '{name}', but specs/{name}/spec.md doesn't exist"))
            continue
        bar = units[name][2]
        start = latest[name].get("start")
        if not start:
            out.append((3, f"{uid} depends on module '{name}', which has no valid `start` record: "
                           f"{how_to_approve(name, None, 'start')}"))
        elif stale_hashes(root, "module", bar, start):
            out.append((3, f"{uid} depends on module '{name}', whose spec or tests changed after approval: "
                           f"{how_to_approve(name, start, 'start')}"))
        status = file_status(bar)
        if status != "done":
            out.append((1, f"{uid} depends on module '{name}', which is '{status or 'without a status'}', not 'done'. "
                           "Finish it and make its tests pass before launching"))
    return out


def check_modules(root: Path, units: dict, latest: dict, before: Before, report: Report) -> None:
    registry = load_registry(root)
    for uid, (kind, _, bar) in units.items():
        if kind != "experiment" or not bar.is_file() or card_status(root, bar, registry) not in RAN:
            continue
        if before.status(uid, bar) in RAN:
            continue  # launched before this change; a module may have been reopened since
        for code, message in module_problems(root, units, latest, uid):
            report.fail(code, "modules", message)


def spec_test_files(bar: Path) -> list[str]:
    try:
        return approve.test_files(approve.read_text(bar))
    except (approve.Refusal, OSError):
        return []


def attribute(root: Path, units: dict, latest: dict, base: str | None, before: Before,
              report: Report) -> tuple[set[str], set[str], str] | None:
    """(changed files, unit ids, how) or None when git can't say."""
    code, _ = git(root, "rev-parse", "--show-toplevel")
    if code != 0:
        report.note("scope: not a git repository; scope not checked")
        return None
    branch = os.environ.get("GITHUB_HEAD_REF") or git(root, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    from_branch = branch_unit(branch, units)
    changed = uncommitted(root)
    named: set[str] = set()
    if base:
        if git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")[0] != 0:
            report.fail(1, "scope", f"can't resolve the base '{base}' (in CI, check out with full history)")
            return None
        _, diff = git(root, "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD")
        changed |= {p for p in diff.split("\0") if p}
        _, log = git(root, "log", "--format=%(trailers:key=Unit,valueonly,separator=%x2c)%x1e", f"{base}..HEAD")
        named = {v.strip() for entry in log.split("\x1e") for v in entry.split(",") if v.strip()}
        if not named and from_branch:
            named.add(from_branch)
        how = f"commits {base}..HEAD"
    else:
        registry = load_registry(root)
        for uid, (kind, _, bar) in units.items():
            status = card_status(root, bar, registry) if kind == "experiment" else file_status(bar)
            if status == "done":
                active = before.status(uid, bar) != "done"  # or marking it done would turn the check off
            else:
                active = status in ACTIVE if kind == "experiment" else "start" in latest[uid]
            if active:
                named.add(uid)
        if from_branch:
            named.add(from_branch)
        how = "local: uncommitted changes, active units"
    for uid in sorted(named - set(units)):
        report.fail(1, "scope", f"a `Unit: {uid}` trailer names a unit that doesn't exist; fix the trailer")
    named &= set(units)
    for path in changed:
        top_dir = path.split("/", 1)[0]
        if top_dir in ("configs", "launchers", "results"):
            owner = [u for u, (k, _, _) in units.items() if k == "experiment" and matches(unit_paths(u), path)]
            if owner:
                named.add(max(owner, key=len))
            elif top_dir != "results":
                report.fail(1, "scope", f"{path} belongs to no experiment: configs and launchers are named after their card's ID")
    return changed, named, how


def check_scope(root: Path, units: dict, latest: dict, base: str | None, before: Before, flagged: set[str],
                review_only: list[str], report: Report) -> None:
    """Changed files against approved scopes; `flagged` units were already reported by the work check."""
    got = attribute(root, units, latest, base, before, report)
    if got is None:
        return
    changed, named, how = got
    if not changed:
        return
    if not named:
        high_risk = sorted(p for p in changed if matches(review_only, p))
        if high_risk:
            report.fail(3, "scope", f"[review-only] files changed without an approved unit ({', '.join(high_risk)}): they "
                                    "need an approved card or infra-spec whose scope names them, and a `Unit: <ID>` "
                                    "trailer in the commit")
        else:
            report.note(f"scope: no unit attributed ({how}); scope not checked")
        return
    allowed: list[str] = []
    unapproved = []
    finished: dict[str, list[str]] = {}
    for uid in sorted(named):
        kind, unit_dir, bar = units[uid]
        allowed.append(unit_dir.relative_to(root).as_posix() + "/**")
        if kind == "module":
            allowed += spec_test_files(bar)
        start = latest[uid].get("start")
        if start and before.finished(uid, units[uid]):
            finished[uid] = start["scope"]
        elif start:
            allowed += start["scope"]
        else:
            unapproved.append(uid)
            own_work = sorted(p for p in changed if kind == "experiment" and matches(unit_paths(uid), p))
            if kind == "experiment":
                allowed += unit_paths(uid)  # reported here or by the work check, not again as stray
            if own_work and uid not in flagged:
                report.fail(3, "scope", f"{uid} has work but no `start` record ({', '.join(own_work)}): "
                                        f"{how_to_approve(uid, None, 'start')}")
    stray = sorted(p for p in changed if not always_allowed(p) and not matches(allowed, p))
    for uid, scope in finished.items():
        late = [p for p in stray if matches(scope, p)]
        if late:
            stray = [p for p in stray if p not in late]
            report.fail(3, "scope", f"{uid} was already done before this change, so its approval doesn't cover new work "
                                    f"({', '.join(late)}). Use a new unit, or the researcher approves it again: "
                                    f"{how_to_approve(uid, None, 'start')}")
    if not stray:
        return
    listed = ", ".join(stray[:20]) + (f" and {len(stray) - 20} more" if len(stray) > 20 else "")
    if unapproved:
        report.fail(3, "scope", f"changes outside every approved scope ({listed}) while {', '.join(unapproved)} "
                                f"has no `start` record: work needs an approved card or infra-spec first ("
                                + "; ".join(how_to_approve(u, None, 'start') for u in unapproved) + ")")
    else:
        report.fail(1, "scope", f"files outside the approved scope of {', '.join(sorted(named))} ({how}): {listed}. {OUT_OF_SCOPE}")


# ---------------------------------------------------------------- protected paths


def load_protected(root: Path, report: Report) -> list[tuple[str, bool]] | None:
    path = root / "scripts" / "protected-paths.txt"
    if not path.is_file():
        report.fail(3, "protected", "scripts/protected-paths.txt is missing; the researcher restores it from the kit")
        return None
    entries, errors = [], []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        review_only = line.endswith(REVIEW_ONLY)
        pattern = line[: -len(REVIEW_ONLY)].strip() if review_only else line
        body = pattern[:-3] if pattern.endswith("/**") else pattern
        if (not pattern.startswith("/") or "!" in pattern or "**" in body or "\\" in pattern
                or any(c.isspace() for c in pattern) or ".." in pattern.split("/")):
            errors.append(f"line {n}: '{raw.strip()}'")
            continue
        entries.append((pattern, review_only))
    if errors:
        report.fail(3, "protected", "scripts/protected-paths.txt has entries outside the shared syntax "
                                    "(leading `/`, `*` within a segment, trailing `/**`, no `!`): " + "; ".join(errors))
    return entries


def check_codeowners(root: Path, entries: list[tuple[str, bool]], report: Report) -> None:
    found = next((root / p for p in CODEOWNERS_PATHS if (root / p).is_file()), None)
    if found is None:
        report.note("protected: no CODEOWNERS file; protected paths have no required reviewer")
        return
    owned, after = set(), []
    protected = {p for p, _ in entries}
    for line in found.read_text(encoding="utf-8").splitlines():
        parts = line.split("#", 1)[0].split()
        if not parts:
            continue
        if parts[0] in protected and len(parts) > 1:
            owned.add(parts[0])
        elif owned:
            after.append(parts[0])
    missing = [p for p, _ in entries if p not in owned]
    rel = found.relative_to(root).as_posix()
    if after:
        report.fail(3, "protected", f"{rel} has lines after the protected paths ({', '.join(after)}). The last matching "
                                    "line wins, so they can take a protected path from its owner. The researcher "
                                    "moves them above, or runs `python scripts/codeowners.py --owner … --write`")
    if missing:
        report.fail(3, "protected", f"{rel} has no owner line for: {', '.join(missing)}. "
                                    "The researcher runs `python scripts/codeowners.py --owner … --write`")


def claude_rules(pattern: str) -> list[str]:
    """The Claude Code deny rules generated from one protected-paths entry.

    Edit rules cover every built-in editing tool. Write(path) is accepted by
    Claude Code but never matches, so it isn't generated or required.
    """
    return [f"Edit({pattern})"]


def check_deny_rules(root: Path, entries: list[tuple[str, bool]], report: Report) -> None:
    harness = os.environ.get("RDD_HARNESS_DIR", ".claude")
    settings = root / harness / "settings.json"
    if harness != ".claude":
        report.note(f"protected: deny rules for {harness} are not checked (format not verified)")
        return
    try:
        deny = json.loads(settings.read_text(encoding="utf-8")).get("permissions", {}).get("deny", [])
    except OSError:
        deny = []
    except ValueError as exc:
        report.fail(3, "protected", f"{harness}/settings.json is not valid JSON ({exc})")
        return
    deny = set(deny) if isinstance(deny, list) else set()
    generated = {r for p, _ in entries for r in claude_rules(p)}
    if not deny & generated:
        report.note(f"protected: no deny rules from protected-paths.txt in {harness}/settings.json")
        return
    missing = [r for p, ro in entries if not ro for r in claude_rules(p) if r not in deny]
    if APPROVE_RULE not in deny:
        missing.append(APPROVE_RULE)
    blocking = [r for p, ro in entries if ro for r in claude_rules(p) if r in deny]
    if missing:
        report.fail(3, "protected", f"{harness}/settings.json lacks deny rules for: {', '.join(missing)}. "
                                    "The researcher runs `python scripts/deny_rules.py --write`")
    if blocking:
        report.fail(3, "protected", f"{harness}/settings.json denies [review-only] paths, which the agent must be "
                                    f"able to write: {', '.join(blocking)}")


# ---------------------------------------------------------------- kit scripts


def run_script(root: Path, name: str, code: int, check: str, report: Report) -> None:
    script = Path(__file__).resolve().parent / name
    if not script.is_file():
        report.fail(3, check, f"scripts/{name} is missing")
        return
    p = subprocess.run([sys.executable, str(script), "--root", str(root)],
                       cwd=root, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        detail = (p.stdout + p.stderr).strip().splitlines()
        report.fail(code, check, f"scripts/{name} failed:\n      " + "\n      ".join(detail[-30:]))
        return
    for line in p.stdout.splitlines():
        if line.startswith("note: "):
            report.note(f"{check}: {line[len('note: '):]}")


# ---------------------------------------------------------------- main


def run(root: Path, base: str | None) -> Report:
    report = Report()
    units = find_units(root)
    latest = check_approvals(root, units, report)
    check_state(root, units, latest, report)
    before = Before(root, base)
    check_modules(root, units, latest, before, report)
    flagged = check_work_on_disk(root, units, latest, report)
    entries = load_protected(root, report)
    review_only = [p for p, ro in entries or [] if ro]
    check_scope(root, units, latest, base, before, flagged, review_only, report)
    run_script(root, "check_frozen.py", 3, "frozen", report)
    run_script(root, "validate_registry.py", 1, "registry", report)
    run_script(root, "check_placeholders.py", 1, "placeholders", report)
    if entries is not None:
        check_codeowners(root, entries, report)
        check_deny_rules(root, entries, report)
    return report


def run_launch(root: Path, uid: str) -> Report:
    report = Report()
    units = find_units(root)
    if uid not in units or units[uid][0] != "experiment":
        report.fail(1, "modules", f"no experiment '{uid}'")
        return report
    latest = check_approvals(root, units, Report())  # other units' problems don't matter here
    for code, message in module_problems(root, units, latest, uid):
        report.fail(code, "modules", message)
    return report


def print_report(report: Report) -> None:
    for note in report.notes:
        print(f"note: {note}")
    if not report.failures:
        print("check record: all checks passed")
        return
    human = [f for f in report.failures if f[0] == 3]
    agent = [f for f in report.failures if f[0] == 1]
    if human:
        print(f"\nBlocked on the researcher ({len(human)}); the agent stops and reports these:")
        for _, check, msg in human:
            print(f"  [{check}] {msg}")
    if agent:
        print(f"\nFixable by the agent ({len(agent)})" + (", after the researcher acts:" if human else ":"))
        for _, check, msg in agent:
            print(f"  [{check}] {msg}")
    print(f"\ncheck record: {len(report.failures)} failure(s), exit {report.exit_code()}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The record checks of check.sh record.")
    ap.add_argument("--root", default=".", help="project root (default: current directory)")
    ap.add_argument("--base", help="base ref for scope attribution (default: $RDD_CHECK_BASE, origin/$GITHUB_BASE_REF)")
    ap.add_argument("--launch", metavar="ID", help="only check that this experiment's modules are ready")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        report = run_launch(root, args.launch) if args.launch else run(root, resolve_base(args.base))
    except Exception as exc:  # the checker is protected: a crash needs a human
        print(f"check record: the checker crashed ({type(exc).__name__}: {exc}); "
              "the researcher reports it to the kit", file=sys.stderr)
        return 3
    print_report(report)
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
