#!/usr/bin/env python3
"""Verify that frozen artifacts have not changed.

Recomputes the checksum of every entry in the frozen manifest and compares it to
the stored value. A mismatch means a frozen eval set / split / reference
checkpoint was mutated — a stop-and-investigate event
(reference/frozen-artifacts-policy.md). Cross-platform: standard library only.

Manifest format (default data/frozen-manifest.json):
    {"frozen": [{"id": "...", "path": "...", "checksum": "sha256:...", ...}, ...]}

Usage:
    python scripts/check_frozen.py [--root .] [--manifest data/frozen-manifest.json]
    python scripts/check_frozen.py --write   # fill in missing checksums (first freeze)

An artifact that is missing but gitignored is reported as `note: ... NOT
VERIFIED` and doesn't fail: a fresh clone or CI never has it. Results that used
it are only trustworthy if the check verified it on the machine that ran them.
A folder that holds only placeholder files (.gitkeep, .keep, .gitignore,
README.md) counts as missing, if git ignores new files in it. A pattern such as
`*.bin` doesn't show that, so ignore the folder's contents (`data/x/*`).
A missing artifact that git should have, or one with no checksum, still fails.
So does a folder with only part of its data: one checksum covers all of it.

Exit code 0 if every artifact present matches, 1 on any other problem.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


# Files that keep an otherwise empty folder in git. They aren't data.
PLACEHOLDERS = {".gitkeep", ".keep", ".gitignore", "README.md"}


def hash_path(path: Path) -> str:
    """sha256 of a file, or of a directory's sorted (relpath, contents)."""
    h = hashlib.sha256()
    if path.is_file():
        _feed_file(h, path)
    elif path.is_dir():
        for f in sorted(p for p in path.rglob("*") if p.is_file()):
            # Include the relative path so renames/moves are detected.
            h.update(str(f.relative_to(path)).replace("\\", "/").encode("utf-8"))
            _feed_file(h, f)
    else:
        raise FileNotFoundError(path)
    return "sha256:" + h.hexdigest()


def _feed_file(h: "hashlib._Hash", path: Path) -> None:
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)


def only_placeholders(path: Path) -> bool:
    """True for a folder whose only files, if any, are placeholders."""
    return path.is_dir() and all(
        p.name in PLACEHOLDERS for p in path.rglob("*") if not p.is_dir())


def data_not_in_git(root: Path, rel: str) -> bool:
    """True if git ignores this artifact's data and tracks none of it, so its
    absence is expected in a fresh clone."""
    bare = rel.rstrip("/")
    try:
        p = subprocess.run(["git", "ls-files", "-z", "--", bare],
                           cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return False
    if p.returncode != 0:
        return False
    if any(f.rsplit("/", 1)[-1] not in PLACEHOLDERS for f in p.stdout.split("\0") if f):
        return False  # git has data here, so a clone should too
    # A `dir/` pattern doesn't match a missing directory written without its
    # slash, and `dir/*` ignores the contents but not the folder.
    for form in (bare, bare + "/", bare + "/rdd-frozen-probe"):
        try:
            p = subprocess.run(["git", "check-ignore", "-q", "--", form],
                               cwd=root, capture_output=True, check=False)
        except OSError:
            return False
        if p.returncode == 0:
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".")
    ap.add_argument("--manifest", default="data/frozen-manifest.json")
    ap.add_argument("--write", action="store_true",
                    help="record checksums for entries that have none yet (initial freeze)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    manifest_path = root / args.manifest
    if not manifest_path.exists():
        print(f"no frozen manifest at {args.manifest} — nothing to check.")
        return 0

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data.get("frozen", [])
    problems: list[str] = []
    wrote = False
    verified = 0
    absent = 0

    for rec in entries:
        if rec.get("retired"):
            continue
        rid = rec.get("id", "<no id>")
        rel = rec.get("path")
        if not rel:
            problems.append(f"{rid}: manifest entry has no 'path'")
            continue
        target = root / rel
        stored = rec.get("checksum")
        empty = only_placeholders(target)
        try:
            actual = hash_path(target)
        except FileNotFoundError:
            actual = None

        if stored and actual != stored and (actual is None or empty) \
                and data_not_in_git(root, rel):
            absent += 1
            print(f"note: {rid}: NOT VERIFIED, {rel} is gitignored and its data "
                  "is not on this machine")
            continue
        if actual is None:
            problems.append(f"{rid}: frozen path missing on disk: {rel}")
            continue

        if not stored:
            if empty:
                problems.append(f"{rid}: {rel} holds no data, nothing to freeze")
            elif args.write:
                rec["checksum"] = actual
                wrote = True
                verified += 1
                print(f"{rid}: recorded checksum {actual}")
            else:
                problems.append(f"{rid}: no checksum recorded (run with --write to freeze)")
        elif stored != actual:
            problems.append(f"{rid}: CHECKSUM MISMATCH -- frozen artifact changed!\n"
                            f"      stored: {stored}\n      actual: {actual}")
        else:
            verified += 1

    if wrote:
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    if problems:
        print("frozen-artifact check FAILED:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"frozen-artifact check OK ({verified} verified"
          + (f", {absent} NOT VERIFIED" if absent else "") + ").")
    return 0


if __name__ == "__main__":
    sys.exit(main())
