#!/usr/bin/env python3
"""Generate the Claude Code deny rules from scripts/protected-paths.txt.

Prints the rules as JSON. With --write it adds the missing ones to
.claude/settings.json in one edit, keeping everything else in the file. It
never removes a rule. Run --write as the LAST installation step: the rules take
effect at once and stop the agent from editing the hooks, the settings and the
check scripts. After that the researcher runs it, not the agent.

Rules:
  Edit   one per protected-paths entry, except [review-only] ones. Claude Code
         applies Edit rules to every built-in editing tool; a Write(path) rule
         is accepted but never matches.
  Read   .env, .env.local, plus --read (ignored files that hold secrets,
         sensitive data). A Read rule also blocks editing the file.
  Bash   commands that discard uncommitted work, merge a PR, approve a gate or
         start a nested headless agent, plus --bash (the project's publish,
         deploy and data-deletion commands).

These rules match text. They prevent accidents and are not a security boundary:
`bash -c`, a script file or a subprocess gets past them. CI and branch rules
hold the line. Other harnesses: reference/deny-rules.md.

Usage:
  python scripts/deny_rules.py [--read PATTERN ...] [--bash PATTERN ...]
                               [--write] [--root .]

  --read "/data/private/**"    --bash "twine upload *" "rclone delete *"

Exit code 0 on success, 1 on any refusal. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_record  # noqa: E402  (shared parser and rule format)

READ = (".env", ".env.local")
BASH = (
    # discard uncommitted work
    "git * --hard*",
    "git checkout -- *",
    "git clean *",
    "git restore *",
    "git stash drop *",
    # merge
    "gh pr merge *",
    # nested headless agents: they would show the agent the one-time code
    "claude -p*",
    "claude --print*",
    "claude * -p*",
    "claude * --print*",
    "codex exec*",
    "codex * exec*",
    "cursor-agent*",
    "grok -p*",
    "grok --single*",
    "grok * -p*",
    "grok * --single*",
)
# Only with the approval hook installed: the agent must not run it with a
# hand-made payload, nor read the one-time code Claude Code saves in its files.
APPROVAL_HOOK = "approve-by-word.sh"
APPROVAL_RULES = (
    "Bash(*approve-by-word*)",
    "Read(~/.claude/projects/*/*.jsonl)",
    "Read(~/.claude/history.jsonl)",
)


def build(root: Path, read: list[str], bash: list[str]) -> list[str]:
    report = check_record.Report()
    entries = check_record.load_protected(root, report)
    if report.failures:
        raise ValueError(report.failures[0][2])
    rules = [r for p, review_only in entries or [] if not review_only for r in check_record.claude_rules(p)]
    rules += [f"Read({p})" for p in (*READ, *read)]
    rules += [f"Bash({c})" for c in BASH] + [check_record.APPROVE_RULE]
    if (root / os.environ.get("RDD_HARNESS_DIR", ".claude") / "hooks" / APPROVAL_HOOK).is_file():
        rules += APPROVAL_RULES
    rules += [f"Bash({c})" for c in bash]
    return list(dict.fromkeys(rules))


def merge(path: Path, rules: list[str]) -> list[str]:
    """Add the missing rules to the settings file; return the ones added."""
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a JSON object")
    permissions = data.setdefault("permissions", {})
    deny = permissions.setdefault("deny", []) if isinstance(permissions, dict) else None
    if not isinstance(deny, list):
        raise ValueError(f"{path}: permissions.deny must be a list")
    added = [r for r in rules if r not in deny]
    if added:
        deny.extend(added)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    return added


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the Claude Code deny rules.")
    ap.add_argument("--read", nargs="+", action="extend", default=[], metavar="PATTERN", help="more files the agent must not read")
    ap.add_argument("--bash", nargs="+", action="extend", default=[], metavar="PATTERN", help="more commands to deny")
    ap.add_argument("--write", action="store_true", help="add the missing rules to .claude/settings.json")
    ap.add_argument("--root", default=".", help="project root (default: current directory)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        rules = build(root, args.read, args.bash)
        if not args.write:
            print(json.dumps({"permissions": {"deny": rules}}, indent=2, ensure_ascii=False))
            return 0
        added = merge(root / ".claude" / "settings.json", rules)
    except (OSError, ValueError) as exc:
        print(f"deny_rules: {exc}", file=sys.stderr)
        return 1
    print(f"deny_rules: added {len(added)} rule(s) to .claude/settings.json; {len(rules) - len(added)} already there")
    return 0


if __name__ == "__main__":
    sys.exit(main())
