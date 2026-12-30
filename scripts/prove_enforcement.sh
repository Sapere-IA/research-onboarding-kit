#!/usr/bin/env bash
# prove_enforcement.sh: show that an installed RDD harness really blocks what it
# claims to block. Onboarding runs it from the kit (instructions.md, Phase 4); it
# is not installed into the project.
#
#   bash <kit>/scripts/prove_enforcement.sh [--root DIR] [--harness-dir DIR] [--keep]
#
#   --root          the project (default: current directory)
#   --harness-dir   where its hooks are (default: $RDD_HARNESS_DIR, else .claude)
#   --keep          keep the clone, with a fake .env, to try the deny rules in it
#
# It clones the project into a temporary folder, copies the uncommitted files
# over (not ignored files, nor untracked .env files), removes the git remote and
# works only there: the project itself is never changed. In the clone it adds a
# made-up experiment, feeds the installed hooks the payloads a harness would
# send, breaks the record on purpose and compares each exit code with the
# expected one. It approves only that made-up experiment.
#
# With on-stop.sh installed it runs `check.sh all` twice, so the project's own
# checks run, in the clone. It does not prove that the harness calls the hooks,
# nor that deny rules are enforced: that needs a live session.
#
# Exit codes: 0 everything behaved as expected, 1 something didn't, 2 it could
# not run. Needs bash, git, jq and Python 3.
set -u

root=.
harness="${RDD_HARNESS_DIR:-.claude}"
keep=0
while [ $# -gt 0 ]; do
  case "$1" in
    --root|--harness-dir)
      [ $# -ge 2 ] || { echo "prove_enforcement: $1 needs a value" >&2; exit 2; }
      if [ "$1" = --root ]; then root=$2; else harness=${2%/}; fi
      shift 2 ;;
    --keep) keep=1; shift ;;
    *) echo "usage: prove_enforcement.sh [--root DIR] [--harness-dir DIR] [--keep]" >&2; exit 2 ;;
  esac
done

die() { echo "prove_enforcement: $1" >&2; exit 2; }
for c in git jq; do command -v "$c" >/dev/null 2>&1 || die "$c is not installed"; done
py=$(command -v python3 || command -v python) || die "Python 3 is not installed"
root=$(git -C "$root" rev-parse --show-toplevel 2>/dev/null) || die "the project is not a git repository"
[ -f "$root/scripts/check.sh" ] || die "$root/scripts/check.sh not found: install the harness first"

# The caller's session must not leak into the clone.
unset CLAUDE_PROJECT_DIR CURSOR_PROJECT_DIR CLAUDE_CODE_REMOTE RDD_CHECK_ALL RDD_CHECK_BASE
unset GITHUB_BASE_REF GITHUB_HEAD_REF RDD_HOOK_OUTPUT RDD_HOOK_FILE RDD_HOOK_COMMAND
unset RDD_HOOK_CONTENT RDD_HOOK_TOOL RDD_HOOK_SESSION RDD_HOOK_EVENT RDD_HOOK_PROMPT

tmp=$(mktemp -d "${TMPDIR:-/tmp}/rdd-prove.XXXXXX") || die "can't create a temporary folder"
# shellcheck disable=SC2329,SC2317  # called by the trap
cleanup() { [ "$keep" = 1 ] || rm -rf "$tmp"; }
trap cleanup EXIT
clone="$tmp/project"
mkdir "$tmp/state"
export TMPDIR="$tmp/state" RDD_PROJECT_DIR="$clone" RDD_HARNESS_DIR="$harness"

# ---- the clone: last commit plus uncommitted work ----
git clone -q "$root" "$clone" 2>/dev/null || die "git clone failed"
if git -C "$root" rev-parse -q --verify HEAD >/dev/null; then
  { git -C "$root" diff --name-only --no-renames --diff-filter=d -z HEAD
    git -C "$root" ls-files -o --exclude-standard -z; } > "$tmp/files"
  git -C "$root" diff --name-only --no-renames --diff-filter=D -z HEAD > "$tmp/deleted"
else
  git -C "$root" ls-files -co --exclude-standard -z > "$tmp/files"
  : > "$tmp/deleted"
fi
while IFS= read -r -d '' f; do
  case "${f##*/}" in
    .env|.env.*) git -C "$root" ls-files --error-unmatch -- "$f" >/dev/null 2>&1 || continue ;;
  esac
  case "$f" in */) echo "note: $f is a nested git repository; not copied"; continue ;; esac
  mkdir -p "$clone/$(dirname "$f")"
  cp -pR "$root/$f" "$clone/$f" || die "can't copy $f"
done < "$tmp/files"
while IFS= read -r -d '' f; do rm -f "$clone/$f"; done < "$tmp/deleted"

cd "$clone" || die "can't enter the clone"
git remote remove origin 2>/dev/null
git config user.name "RDD enforcement proof"
git config user.email "proof@example.invalid"
git config commit.gpgsign false
git config core.hooksPath /dev/null
save() {
  git add -A
  git commit -q --allow-empty -m "$1" || die "can't commit in the clone"
}
save "proof: the harness as installed"

# ---- reporting ----
failed=0; ran=0; code=0; out=""
row() { printf '%-4s  %-62s %s\n' "$1" "$2" "$3"; }
skip() { row SKIP "$1" "$2"; }
judge() {  # $1 = what, $2 = expected code, $3 = extra condition (0 = met), $4 = what it checks
  ran=$((ran + 1))
  if [ "$code" -eq "$2" ] && [ "${3:-0}" -eq 0 ]; then
    row ok "$1" "exit $code${4:+, $4}"
  else
    failed=$((failed + 1))
    row FAIL "$1" "got exit $code; expected exit $2${4:+, $4}"
    printf '%s\n' "$out" | tail -n 25 | sed 's/^/        | /'
  fi
}
check() { out=$(bash scripts/check.sh "$@" 2>&1); code=$?; }
hook() {  # $1 = script, $2 = payload
  out=$(printf '%s' "$2" | bash "$harness/hooks/$1" 2>&1); code=$?
}
has() { [ -f "$harness/hooks/$1" ]; }
write_payload() {
  jq -cn --arg f "$clone/$1" --arg d "$clone" \
    '{hook_event_name: "PreToolUse", tool_name: "Write", cwd: $d, tool_input: {file_path: $f, content: "x"}}'
}
stop_payload() { jq -cn --arg s "proof-$1" --arg d "$clone" '{hook_event_name: "Stop", session_id: $s, cwd: $d}'; }

echo "Proving enforcement in a temporary clone of $root"
echo

# ---- 1. the clean clone passes ----
check record
judge "check.sh record, clean clone" 0
if [ "$code" -ne 0 ]; then
  echo
  echo "Stopped: the installed harness doesn't pass its own check, so nothing after this would mean anything."
  exit 1
fi

# ---- 2. the Stop hook ----
registry=experiments/registry.json
if has on-stop.sh; then
  export CLAUDE_CODE_REMOTE=true
  hook on-stop.sh "$(stop_payload clean)"
  silent=0; [ -z "$out" ] || silent=1
  judge "on-stop.sh (remote, runs check.sh all), clean clone" 0 "$silent" "no message"
  echo '{' > "$registry"
  hook on-stop.sh "$(stop_payload broken)"
  judge "on-stop.sh (remote), broken registry: agent sent back" 2
  unset CLAUDE_CODE_REMOTE
  git checkout -q -- "$registry"
else
  skip "on-stop.sh" "not installed"
fi

# ---- 3. a made-up experiment, not approved ----
id=E999_rdd-proof
card=experiments/$id/card.md
module=rdd-proof-module
[ ! -e "specs/$module" ] || die "the project already has a module called $module"
[ ! -e "experiments/$id" ] || die "the project already has an experiment called $id"
mkdir -p "experiments/$id"
cat > "$card" <<CARD
---
doc: card
title: $id
experiment_id: $id
status: draft
gate_result: pending
---

## Summary

Made up to prove enforcement.

## Hypothesis

H1: The hooks block this experiment until it is approved.

## Change under test

C1: Nothing.

## Baseline

None.

## Metrics and gate

M1: Exit codes.
G1: They match (M1).

## Modules

- \`$module\`

## Results

Pending.

## Verdict

Pending.
CARD
jq --arg id "$id" --arg c "$card" \
  '.experiments += [{id: $id, status: "draft", gate_result: "pending", card_path: $c}]' \
  "$registry" > "$tmp/registry" || die "can't add the made-up experiment"
cp "$tmp/registry" "$registry"
save "proof: made-up experiment"

approval=experiments/$id/approval.json
launch=block-unapproved-launch.sh
if has "$launch"; then
  hook "$launch" "$(write_payload "launchers/$id.sh")"
  judge "$launch, unapproved experiment" 2
  hook "$launch" "$(write_payload "configs/E998_no-card.yaml")"
  judge "$launch, config without a card" 2
else
  skip "$launch" "not installed"
fi

# ---- 4. approval ----
if has approve-by-word.sh; then
  say() {
    hook approve-by-word.sh "$(jq -cn --arg p "$1" --arg d "$clone" \
      '{hook_event_name: "UserPromptSubmit", session_id: "proof", cwd: $d, prompt: $p}')"
  }
  shown_code() { printf '%s' "$out" | jq -r '.reason // empty' 2>/dev/null | sed -n "s/^  approve $id \([0-9]\{6\}\)\$/\1/p"; }
  # A blocked message answers {"decision": "block"} with exit 0. $1 = record expected (yes|no).
  blocked() {
    [ "$(printf '%s' "$out" | jq -r '.decision // empty' 2>/dev/null)" = block ] || return 1
    if [ "$1" = yes ]; then [ -f "$approval" ]; else [ ! -e "$approval" ]; fi
  }

  say "approve E998_no-card"; blocked no
  judge "approve <unknown unit>" 0 $? "blocked, no record"

  say "approve $id"; word=$(shown_code)
  blocked no && [ -n "$word" ]
  judge "approve <ID>: shows a code" 0 $? "blocked, no record"

  wrong=000000; [ "$word" != "$wrong" ] || wrong=111111
  say "approve $id $wrong"; blocked no
  judge "approve <ID> <wrong code>" 0 $? "blocked, no record"

  sed 's/^H1: .*/H1: Changed after the code was shown./' "$card" > "$tmp/card" && cp "$tmp/card" "$card"
  say "approve $id ${word:-000000}"; blocked no
  judge "approve <ID> <code> after the bar changed" 0 $? "blocked, no record"
  git checkout -q -- "$card"

  say "approve $id"; word=$(shown_code)
  say "approve $id ${word:-000000}"; blocked yes
  judge "approve <ID> <code>" 0 $? "blocked, record written"
else
  skip "approve-by-word.sh" "not installed"
  out=$("$py" scripts/approve.py "$id" 2>&1); code=$?
  judge "approve.py <ID>" 0
fi
save "proof: approval"
check record
judge "check.sh record, approved experiment" 0
if has "$launch"; then
  hook "$launch" "$(write_payload "configs/$id.yaml")"
  judge "$launch, approved experiment, config" 0
  hook "$launch" "$(write_payload "launchers/$id.sh")"
  judge "$launch, module it depends on is missing" 2
fi

# ---- a module: its approval locks the tests, and the launch waits for it ----
spec=specs/$module/spec.md
mkdir -p "specs/$module"
echo 'exit 0' > "specs/$module/proof_check.sh"
cat > "$spec" <<SPEC
---
doc: infra-spec
title: $module
status: draft
---

## Summary

Made up to prove enforcement.

## Contract

None.

## Requirements

REQ-1: The launch waits for this module.

## Acceptance tests

AT-1: The launch hook blocks until it is done (REQ-1).

## Test files

- \`specs/$module/proof_check.sh\`

## Files to change

- \`specs/$module/\`

## Out of scope

- Everything else.

## Tasks

1. [ ] T1: Nothing.
SPEC
out=$("$py" scripts/approve.py "$module" 2>&1); code=$?
judge "approve.py <module>" 0
if has "$launch"; then
  hook "$launch" "$(write_payload "launchers/$id.sh")"
  judge "$launch, module approved but not done" 2
fi
sed -e 's/^status: draft/status: done/' -e 's/^1\. \[ \]/1. [x]/' "$spec" > "$tmp/spec" && cp "$tmp/spec" "$spec"
save "proof: module done"
check record
judge "check.sh record, module done (progress edits keep the approval)" 0
if has "$launch"; then
  hook "$launch" "$(write_payload "launchers/$id.sh")"
  judge "$launch, module done" 0
fi
echo 'exit 0 # weaker' > "specs/$module/proof_check.sh"
check record
judge "check.sh record, module test edited after approval" 3
git checkout -q -- "specs/$module"

# ---- 5. the bar changes after approval ----
sed 's/^G1: .*/G1: An easier gate (M1)./' "$card" > "$tmp/card" && cp "$tmp/card" "$card"
check record
judge "check.sh record, gate edited after approval" 3
if has on-stop.sh; then
  hook on-stop.sh "$(stop_payload blocked)"
  [ -n "$(printf '%s' "$out" | jq -r '.systemMessage // empty' 2>/dev/null)" ]
  judge "on-stop.sh, gate edited after approval" 0 $? "message to the researcher"
fi
git checkout -q -- "$card"

# ---- 6. frozen artifacts ----
if has block-frozen-writes.sh; then
  mkdir -p data
  echo '{"frozen": [{"id": "rdd-proof", "path": "data/rdd-proof"}]}' > data/frozen-manifest.json
  hook block-frozen-writes.sh "$(write_payload "data/rdd-proof/x.csv")"
  judge "block-frozen-writes.sh, frozen path" 2
  hook block-frozen-writes.sh "$(write_payload "data/other.csv")"
  judge "block-frozen-writes.sh, other path" 0
else
  skip "block-frozen-writes.sh" "not installed"
fi

echo
if [ "$keep" = 1 ]; then
  git reset -q --hard && git clean -qfd
  [ -e .env ] || echo 'FAKE_SECRET=not-a-real-secret' > .env
  echo "Clone kept, with a fake .env: $clone"
  echo "Delete $tmp when you're done."
fi
if [ "$failed" -gt 0 ]; then
  echo "$failed of $ran checks did not behave as expected."
  exit 1
fi
echo "All $ran checks behaved as expected."
