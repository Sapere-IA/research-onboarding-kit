#!/usr/bin/env bash
# check.sh: the project's check script (contract shared with the SDD kit).
#
#   scripts/check.sh record [--base REF]   the kit's own checks only; runs no
#                                          project code, safe everywhere
#   scripts/check.sh all    [--base REF]   record, plus the project's checks
#                                          (project_checks below); cloud
#                                          sessions and CI, or locally when the
#                                          researcher opts in
#
# Exit codes: 0 everything passed, 1 a failure the agent can fix, 3 blocked on
# a human (no approval, the bar changed, protected content no longer matches).
# When both occur, 3 wins. Every check runs; failures are listed at the end.
# This file is protected (scripts/protected-paths.txt): only a human edits it.
set -u

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)

# ---------------------------------------------------------------------------
# The project's own checks, run by `check.sh all` from the project root: tests,
# lint, type check, build and acceptance tests, as agreed at onboarding.
# Return 0 when they pass; any other code counts as agent-fixable (1).
# The installer replaces the body below and sets project_checks_configured=1;
# until then `all` is blocked (3).
project_checks_configured=0
project_checks() {
  echo "check.sh all: no project checks configured; the researcher adds them to project_checks() in scripts/check.sh" >&2
}
# ---------------------------------------------------------------------------

usage() {
  echo "usage: scripts/check.sh record|all [--base REF]" >&2
}

mode=${1:-}
case "$mode" in
  record|all) shift ;;
  *) usage; exit 1 ;;
esac

py=${PYTHON:-}
if [ -z "$py" ]; then
  if command -v python3 >/dev/null 2>&1; then py=python3
  elif command -v python >/dev/null 2>&1; then py=python
  else
    echo "check.sh: Python 3 is not installed; the researcher installs it" >&2
    exit 3
  fi
fi

"$py" "$here/check_record.py" --root "$root" "$@"
record=$?
case "$record" in
  0|1|3) ;;
  *) echo "check.sh: check_record.py exited $record; treating it as blocked" >&2; record=3 ;;
esac

if [ "$mode" = record ]; then
  exit "$record"
fi

echo
echo "check all: project checks"
(cd "$root" && project_checks)
project=$?
if [ "$project_checks_configured" != 1 ]; then
  project=3
elif [ "$project" -eq 0 ]; then
  echo "check all: project checks passed"
else
  echo "check all: project checks failed (exit $project)"
  project=1
fi

if [ "$record" -eq 3 ] || [ "$project" -eq 3 ]; then
  exit 3
elif [ "$record" -ne 0 ] || [ "$project" -ne 0 ]; then
  exit 1
fi
exit 0
