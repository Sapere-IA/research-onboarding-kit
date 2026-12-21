#!/usr/bin/env python3
"""Record a human approval of an RDD unit in <unit-dir>/approval.json.

The human runs this, never the agent (the approval prompt hook runs it with
--via prompt after the human typed the phrase and its one-time code). It hashes
what the human approves, copies the scope from the bar, appends one record to
the unit's approval.json (a list; existing records are never changed) and
prints the record. Cross-platform: standard library only.

Units:
  experiment   experiments/<ID>/card.md      (gates: start, claim)
  infra module specs/<module>/spec.md        (gate: start only)

Gates and hashes:
  start            the card's bar: Hypothesis, Change under test, Baseline,
                   Metrics and gate (each section from its `## ` heading to
                   the next `## ` heading); for a module, the whole spec.md.
  claim            the card's Results and Verdict. Needs a start record.
  pre-authorized   (--kind pre-authorized) covers ["start", "claim"] and hashes
                   the card's bar as it is now (goblin-mode).

Normalization (shared with the SDD kit): UTF-8, CRLF -> LF, trailing
whitespace stripped per line, then SHA-256. A section also drops its leading
and trailing blank lines.

Scope (paths the unit may change), copied from the bar so it is hashed with it:
  experiment   configs/<ID>*, launchers/<ID>*, results/<ID>/**, plus every
               repo path written in backticks in "Change under test".
  module       specs/<module>/**, plus every repo path in backticks in the
               spec's "Files to change" section (required).
  --scope adds patterns to that list; it never removes any.

Usage:
  python scripts/approve.py <unit> [--gate start|claim]
                            [--kind human|pre-authorized] [--scope PATTERN ...]
                            [--via command|prompt] [--approver NAME]
                            [--preview] [--expect-digest HEX] [--root .]

  --preview         print the summary, scope and hashes as JSON; write nothing
                    (the prompt hook's first step).
  --expect-digest   refuse unless the bar still has this digest (from
                    --preview), so the human approves what they were shown.

Exit code 0 on success, 1 on any refusal (the reason is printed on stderr).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BAR_SECTIONS = ("Hypothesis", "Change under test", "Baseline", "Metrics and gate")
CLAIM_SECTIONS = ("Results", "Verdict")
# Words of the approval phrases; a unit with one of these IDs would make a
# phrase ambiguous (`approve claim <unit>`).
RESERVED_IDS = {"claim", "approve", "pre-authorize"}
UNIT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# A backticked token that looks like a repo path: no spaces, not a URL, and
# either containing a slash or ending in a file extension.
PATH_TOKEN = re.compile(r"`([^`\s]+)`")
FILE_EXT = re.compile(r"\.[A-Za-z0-9]{1,8}$")


class Refusal(Exception):
    """A reason to write nothing, shown to the human."""


# ---------------------------------------------------------------- hashing


def normalize(text: str) -> str:
    """The shared normalization: CRLF -> LF, trailing whitespace per line."""
    text = text.replace("\r\n", "\n")
    return "\n".join(line.rstrip() for line in text.split("\n"))


def sha256(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def read_text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal(f"{path} is not UTF-8: {exc}") from exc


def strip_frontmatter(lines: list[str]) -> list[str]:
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                return lines[i + 1:]
    return lines


def sections(text: str) -> dict[str, str]:
    """Map `## ` heading text (case-folded) to its section text.

    A section runs from its heading line to the line before the next `## `
    heading. Headings inside fenced code blocks don't count. Leading and
    trailing blank lines are dropped; the rest is normalized when hashed.
    """
    lines = strip_frontmatter(normalize(text).split("\n"))
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    fence = None
    for line in lines:
        stripped = line.lstrip()
        if fence is None and (stripped.startswith("```") or stripped.startswith("~~~")):
            fence = stripped[:3]
        elif fence is not None and stripped.startswith(fence):
            fence = None
        elif fence is None and line.startswith("## "):
            key = line[3:].strip().casefold()
            if key in found:
                raise Refusal(f"the heading '## {line[3:].strip()}' appears twice")
            current = found[key] = [line]
            continue
        if current is not None:
            current.append(line)
    out = {}
    for key, body in found.items():
        while body and not body[-1].strip():
            body.pop()
        out[key] = "\n".join(body)
    return out


def section_hashes(path: Path, names: tuple[str, ...], label: str) -> tuple[dict[str, str], dict[str, str]]:
    """Hashes and texts of the named sections; refuses if one is missing."""
    found = sections(read_text(path))
    hashes, texts = {}, {}
    missing = [n for n in names if n.casefold() not in found]
    if missing:
        raise Refusal(f"{path} has no section " + ", ".join(f"'## {n}'" for n in missing))
    for name in names:
        text = found[name.casefold()]
        hashes[f"{label}#{name}"] = sha256(text)
        texts[name] = text
    return hashes, texts


def digest(hashes: dict[str, str]) -> str:
    """One value over every hash, for the hook to compare its two steps."""
    joined = "\n".join(f"{k}={v}" for k, v in sorted(hashes.items()))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- units


def resolve_unit(root: Path, unit: str) -> tuple[str, Path, Path]:
    """Return (type, unit_dir, bar_file) for an experiment or infra module."""
    if unit.casefold() in RESERVED_IDS:
        raise Refusal(f"'{unit}' is a word of the approval phrases and can't be a unit ID")
    if not UNIT_ID.match(unit):
        raise Refusal(f"'{unit}' is not a valid unit ID (letters, digits, '.', '_', '-')")
    card = root / "experiments" / unit / "card.md"
    spec = root / "specs" / unit / "spec.md"
    if card.is_file() and spec.is_file():
        raise Refusal(f"'{unit}' is both an experiment and an infra module; rename one")
    if card.is_file():
        return "experiment", card.parent, card
    if spec.is_file():
        return "module", spec.parent, spec
    raise Refusal(f"no unit '{unit}': neither experiments/{unit}/card.md nor specs/{unit}/spec.md exists")


def paths_in(text: str) -> list[str]:
    """Repo paths written in backticks, as scope patterns."""
    out = []
    for token in PATH_TOKEN.findall(text):
        if token.startswith("./"):
            token = token[2:]
        if "://" in token or token.startswith(("/", "~", "$", "-")) or ".." in token.split("/"):
            continue
        if "/" not in token and not FILE_EXT.search(token):
            continue
        out.append(token.rstrip("/") + "/**" if token.endswith("/") else token)
    return out


def unique(items: list[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def validate_pattern(pattern: str) -> str:
    """Scope patterns: relative, `*` within one segment, `/**` only at the end."""
    p = pattern.strip().replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    if not p or p.startswith("/") or ".." in p.split("/"):
        raise Refusal(f"scope pattern '{pattern}' must be a relative path inside the repo")
    body = p[:-3] if p.endswith("/**") else p
    if "**" in body or "!" in body:
        raise Refusal(f"scope pattern '{pattern}': '**' only as a trailing '/**', and no negation")
    return p


# ---------------------------------------------------------------- records


def load_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise Refusal(f"{path} is not valid JSON ({exc}); fix it by hand before approving") from exc
    if not isinstance(data, list):
        raise Refusal(f"{path} must hold a list of records")
    return data


def has_start(records: list[dict]) -> bool:
    return any(isinstance(r, dict) and "start" in (r.get("gate") or []) for r in records)


def git_user(root: Path) -> str:
    try:
        name = subprocess.run(
            ["git", "config", "user.name"], cwd=root, capture_output=True, text=True, check=False
        ).stdout.strip()
    except OSError:
        name = ""
    return name or os.environ.get("USER") or os.environ.get("USERNAME") or ""


def content_lines(text: str) -> list[str]:
    """Non-heading, non-comment, non-blank lines of a section."""
    out, in_comment = [], False
    for line in text.split("\n")[1:]:
        s = line.strip()
        if s.startswith("<!--") or in_comment:
            in_comment = "-->" not in s
            continue
        if s:
            out.append(s)
    return out


def first_line(text: str) -> str:
    lines = content_lines(text)
    return lines[0] if lines else ""


def build(root: Path, args: argparse.Namespace) -> tuple[dict, dict, Path]:
    """Return (record, summary, approval_path), without writing anything."""
    utype, unit_dir, bar = resolve_unit(root, args.unit)
    rel = unit_dir.relative_to(root).as_posix()
    approval = unit_dir / "approval.json"
    records = load_records(approval)

    if args.kind == "pre-authorized":
        if args.gate == "claim":
            raise Refusal("a pre-authorization covers both gates; don't pass --gate claim")
        gates = ["start", "claim"] if utype == "experiment" else ["start"]
    else:
        gates = [args.gate]

    if utype == "module" and args.gate == "claim":
        raise Refusal(f"'{args.unit}' is an infra module: it has no claim gate (tests passing is done)")

    if utype == "experiment":
        bar_hashes, bar_texts = section_hashes(bar, BAR_SECTIONS, "card.md")
        derived = [f"configs/{args.unit}*", f"launchers/{args.unit}*", f"results/{args.unit}/**"]
        derived += paths_in(bar_texts["Change under test"])
        if gates == ["claim"]:
            if not has_start(records):
                raise Refusal(f"no start record for '{args.unit}': approve the card before its verdict")
            hashes, texts = section_hashes(bar, CLAIM_SECTIONS, "card.md")
            summary_text = {"verdict": first_line(texts["Verdict"])}
        else:
            hashes = bar_hashes
            summary_text = {"hypothesis": first_line(bar_texts["Hypothesis"]),
                            "change": first_line(bar_texts["Change under test"]),
                            "metrics_and_gate": content_lines(bar_texts["Metrics and gate"])}
    else:
        text = read_text(bar)
        hashes = {"spec.md": sha256(text)}
        found = sections(text)
        if "files to change" not in found:
            raise Refusal(f"{bar.relative_to(root).as_posix()} has no '## Files to change' section: list the files the module may change there, then approve")
        derived = [f"{rel}/**"] + paths_in(found["files to change"])
        summary_text = {"summary": first_line(found.get("summary", ""))}

    scope = unique([validate_pattern(p) for p in derived + list(args.scope or [])])
    record = {
        "kind": args.kind,
        "unit": args.unit,
        "gate": gates,
        "approver": args.approver or git_user(root),
        "approved_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hashes": hashes,
        "scope": scope,
        "via": args.via,
    }
    if not record["approver"]:
        raise Refusal("no approver name: set `git config user.name` or pass --approver")
    summary = {
        "unit": args.unit,
        "type": utype,
        "kind": args.kind,
        "gate": gates,
        "file": bar.relative_to(root).as_posix(),
        **summary_text,
        "scope": scope,
        "hashes": {k: v[:12] for k, v in hashes.items()},
        "digest": digest(hashes),
    }
    return record, summary, approval


def write_record(path: Path, record: dict) -> None:
    records = load_records(path)
    records.append(record)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Record a human approval in <unit-dir>/approval.json.")
    ap.add_argument("unit", help="experiment ID (experiments/<ID>/) or infra module (specs/<module>/)")
    ap.add_argument("--gate", choices=("start", "claim"), default="start")
    ap.add_argument("--kind", choices=("human", "pre-authorized"), default="human")
    ap.add_argument("--scope", nargs="+", metavar="PATTERN", help="extra scope patterns")
    ap.add_argument("--via", choices=("command", "prompt"), default="command")
    ap.add_argument("--approver", help="default: git config user.name")
    ap.add_argument("--preview", action="store_true", help="print what would be approved; write nothing")
    ap.add_argument("--expect-digest", metavar="HEX", help="refuse unless the bar still has this digest")
    ap.add_argument("--root", default=".", help="project root (default: current directory)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()

    try:
        record, summary, approval = build(root, args)
        if args.preview:
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0
        if args.expect_digest and args.expect_digest != summary["digest"]:
            raise Refusal("the bar changed since it was shown to you; nothing was written. Review it and approve again")
        write_record(approval, record)
    except Refusal as exc:
        print(f"approve: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(record, indent=2, ensure_ascii=False))
    print(f"approve: appended to {approval.relative_to(root).as_posix()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
