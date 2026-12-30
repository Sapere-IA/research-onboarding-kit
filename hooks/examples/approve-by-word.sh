#!/usr/bin/env bash
set -euo pipefail

# MUTATING hook (opt-in; prompt-submit event: Claude Code / Codex `UserPromptSubmit`, Cursor
# `beforeSubmitPrompt`). Lets the human approve by typing a phrase as the whole chat message,
# in two steps (guide §5.2):
#   1. `approve <ID>`, `approve claim <ID>` or `pre-authorize <ID>`: the message is blocked
#      and the human alone sees what they are approving (hypothesis and gate, or the verdict),
#      the scope, short hashes and a one-time code.
#   2. The same phrase followed by the code (`approve <ID> 123456`): the hook runs
#      `scripts/approve.py … --via prompt`, which refuses if the bar changed since step 1.
# Both steps are always blocked, so neither the phrase nor the code reaches the agent.
# Messages whose first word is `approve` or `pre-authorize` with at most four words, but which
# aren't a valid form, are blocked with the correct phrase. Longer messages pass untouched.
#
# Side effects (the kit's only mutating hook):
#   - appends a record to <unit-dir>/approval.json (through scripts/approve.py);
#   - keeps a pending file per project, unit and phrase in ${TMPDIR:-/tmp}/rdd-approve/
#     holding the code's hash, the bar digest, the expiry (10 minutes) and the wrong tries
#     (3 allowed); deleted on success, expiry or the third wrong code.
# Needs bash, jq and Python 3. Without them a candidate message is blocked with the
# `approve.py` command to run instead (fail closed for these messages only).

# ---- RDD hook adapter (identical in every kit hook; contract: hooks/hooks-policy.md) ----
# Reads the harness payload from stdin (Claude Code, Codex, Cursor and Antigravity shapes) or from
# explicit RDD_HOOK_* variables / a file-path argument, and exposes:
#   rdd_project_dir, rdd_file, rdd_command, rdd_content, rdd_tool, rdd_session, rdd_event
# Output helpers: rdd_block "<reason>" (deny + exit) and rdd_context "<text>" (advisory), formatted
# per RDD_HOOK_OUTPUT: exit (default: Claude Code / Codex / Cursor), cursor, antigravity, plain.
rdd_input=""
if [ ! -t 0 ]; then rdd_input="$(cat)"; fi
rdd_jq() {  # $1 = jq filter; prints the first line of the result, or nothing; never fails
  local out=""
  if [ -n "$rdd_input" ] && command -v jq >/dev/null 2>&1; then
    out="$(printf '%s' "$rdd_input" | jq -r "$1" 2>/dev/null | tr -d '\r' | head -n 1)" || true
  fi
  printf '%s' "$out"
  return 0
}
rdd_jq_multi() {  # like rdd_jq but keeps every line (file contents)
  local out=""
  if [ -n "$rdd_input" ] && command -v jq >/dev/null 2>&1; then
    out="$(printf '%s' "$rdd_input" | jq -r "$1" 2>/dev/null | tr -d '\r')" || true
  fi
  printf '%s' "$out"
  return 0
}
rdd_project_dir="${RDD_PROJECT_DIR:-${CLAUDE_PROJECT_DIR:-${CURSOR_PROJECT_DIR:-}}}"
[ -n "$rdd_project_dir" ] || rdd_project_dir="$(rdd_jq '.cwd // .workspacePaths[0]? // empty')"
[ -n "$rdd_project_dir" ] || rdd_project_dir="$(pwd)"
rdd_file="${RDD_HOOK_FILE:-${1:-}}"
[ -n "$rdd_file" ] || rdd_file="$(rdd_jq '.tool_input.file_path // .tool_input.notebook_path // .tool_input.path // .file_path // .toolCall.args.TargetFile // empty')"
rdd_command="${RDD_HOOK_COMMAND:-}"
[ -n "$rdd_command" ] || rdd_command="$(rdd_jq '.tool_input.command // .command // .toolCall.args.CommandLine // empty')"
rdd_content="${RDD_HOOK_CONTENT:-}"
[ -n "$rdd_content" ] || rdd_content="$(rdd_jq_multi '.tool_input.content // .tool_input.new_string // .content // .toolCall.args.CodeContent // .toolCall.args.ReplacementContent // (if ((.edits? // null) | type) == "array" and ((.edits | length) > 0) then (.edits | map(.new_string // "") | join("\n")) else empty end)')"
rdd_tool="${RDD_HOOK_TOOL:-}"
[ -n "$rdd_tool" ] || rdd_tool="$(rdd_jq '.tool_name // .toolCall.name // empty')"
rdd_session="${RDD_HOOK_SESSION:-}"
[ -n "$rdd_session" ] || rdd_session="$(rdd_jq '.session_id // .conversationId // .conversation_id // empty')"
rdd_session="${rdd_session:-no-session}"
rdd_event="${RDD_HOOK_EVENT:-}"
[ -n "$rdd_event" ] || rdd_event="$(rdd_jq '.hook_event_name // empty')"
rdd_event="${rdd_event:-UserPromptSubmit}"
# shellcheck disable=SC2329,SC2317  # helper may be unused in a given hook
rdd_block() {  # deny with a reason, then exit
  case "${RDD_HOOK_OUTPUT:-exit}" in
    antigravity) jq -n --arg r "$1" '{decision: "deny", reason: $r}'; exit 0 ;;
    cursor) jq -n --arg r "$1" '{permission: "deny", user_message: $r, agent_message: $r}'; exit 0 ;;
    *) printf '%s\n' "$1" >&2; exit 2 ;;
  esac
}
# shellcheck disable=SC2329,SC2317  # helper may be unused in a given hook
rdd_context() {  # advisory text for the agent; never blocks
  case "${RDD_HOOK_OUTPUT:-exit}" in
    exit) if command -v jq >/dev/null 2>&1; then
            jq -n --arg e "$rdd_event" --arg r "$1" '{hookSpecificOutput: {hookEventName: $e, additionalContext: $r}}'
          else printf '%s\n' "$1"; fi ;;
    cursor) jq -n --arg r "$1" '{permission: "allow", agent_message: $r}' ;;
    *) printf '%s\n' "$1" >&2 ;;
  esac
}
# ---- end RDD hook adapter ----

# ---- approval by word ----
APPROVE_TTL=600
APPROVE_TRIES=3
APPROVE_PY="$rdd_project_dir/scripts/approve.py"

# Shown to the human only. Not rdd_block: its Cursor form also tells the agent, and the
# code must never reach the agent.
approve_say() {
  case "${RDD_HOOK_OUTPUT:-exit}" in
    cursor) if command -v jq >/dev/null 2>&1; then
              jq -n --arg r "$1" '{continue: false, user_message: $r}'; exit 0
            fi ;;
    exit) if command -v jq >/dev/null 2>&1; then
            jq -n --arg r "$1" '{decision: "block", reason: $r}'; exit 0
          fi ;;
  esac
  printf '%s\n' "$1" >&2
  exit 2
}

prompt="${RDD_HOOK_PROMPT:-}"
[ -n "$prompt" ] || prompt="$(rdd_jq_multi '.prompt // empty')"
# One line, collapsed whitespace, a trailing full stop dropped.
prompt="$(printf '%s' "$prompt" | tr '\r\n\t' '   ' | tr -s ' ' | sed -e 's/^ //' -e 's/ $//' -e 's/\.$//')"
# shellcheck disable=SC2206  # word splitting is the point
words=($prompt)
n=${#words[@]}
[ "$n" -ge 1 ] && [ "$n" -le 4 ] || exit 0
first="$(printf '%s' "${words[0]}" | tr '[:upper:]' '[:lower:]')"
case "$first" in
  approve|pre-authorize) ;;
  *) exit 0 ;;
esac

forms="To approve, type one of these as the whole message:
  approve <ID>          approve an experiment card or infra-spec (gate 1)
  approve claim <ID>    confirm an experiment's verdict (gate 2)
  pre-authorize <ID>    pre-authorize both gates for goblin-mode
then type the same phrase followed by the code it shows you.
Or run: python scripts/approve.py <ID> [--gate claim | --kind pre-authorized]"

# Parse: phrase (start | claim | pre), unit, optional code.
phrase=""; unit=""; code=""
second="$(printf '%s' "${words[1]:-}" | tr '[:upper:]' '[:lower:]')"
if [ "$first" = "pre-authorize" ]; then
  phrase=pre; unit="${words[1]:-}"; code="${words[2]:-}"; extra="${words[3]:-}"
elif [ "$second" = "claim" ]; then
  phrase=claim; unit="${words[2]:-}"; code="${words[3]:-}"; extra=""
else
  phrase=start; unit="${words[1]:-}"; code="${words[2]:-}"; extra="${words[3]:-}"
fi
if [ -z "$unit" ] || [ -n "$extra" ]; then
  approve_say "Not an approval phrase: \"$prompt\". Nothing was sent to the agent.

$forms"
fi
if [ -n "$code" ] && ! printf '%s' "$code" | grep -Eq '^[0-9]{6}$'; then
  approve_say "Not an approval phrase: \"$prompt\". Nothing was sent to the agent.

$forms"
fi
case "$phrase" in
  start) words_shown="approve $unit"; py_args=() ;;
  claim) words_shown="approve claim $unit"; py_args=(--gate claim) ;;
  pre)   words_shown="pre-authorize $unit"; py_args=(--kind pre-authorized) ;;
esac

# Dependencies. Missing ones block this message (it may hold a code) and point to the command.
py=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info[0] < 3)' 2>/dev/null; then
    py="$c"; break
  fi
done
sha() { if command -v sha256sum >/dev/null 2>&1; then sha256sum; else shasum -a 256; fi | cut -d' ' -f1; }
if [ -z "$py" ] || ! command -v jq >/dev/null 2>&1 || [ ! -f "$APPROVE_PY" ]; then
  approve_say "Approval by word is unavailable here (it needs Python 3, jq and scripts/approve.py). Nothing was sent to the agent. Run instead:
  python scripts/approve.py $unit ${py_args[*]:-}"
fi

pending_dir="${TMPDIR:-/tmp}/rdd-approve"
project_key="$(printf '%s' "$rdd_project_dir" | sha | cut -c1-12)"
pending="$pending_dir/$project_key-$(printf '%s' "$phrase $unit" | sha | cut -c1-16).json"
now="$(date +%s)"

if [ -z "$code" ]; then
  # Step 1: show what would be approved and issue a code.
  if ! preview="$(cd "$rdd_project_dir" && "$py" "$APPROVE_PY" "$unit" ${py_args[@]+"${py_args[@]}"} --preview 2>&1)"; then
    approve_say "Can't approve: ${preview#approve: }
Nothing was sent to the agent.

$forms"
  fi
  digest="$(printf '%s' "$preview" | jq -r '.digest')"
  summary="$(printf '%s' "$preview" | jq -r '
    "Unit:   \(.unit) (\(.type), \(.file))",
    "Gate:   \(.gate | join(" + "))\(if .kind == "pre-authorized" then " (pre-authorized for goblin-mode)" else "" end)",
    (if .hypothesis then "Hypothesis: \(.hypothesis)" else empty end),
    (if .change then "Change: \(.change)" else empty end),
    (.metrics_and_gate // [] | .[]),
    (if .verdict then "Verdict: \(.verdict)" else empty end),
    (if (.modules // []) != [] then "Modules: \(.modules | join(", "))" else empty end),
    (if .summary then "Summary: \(.summary)" else empty end),
    (if .test_files then "Tests:  \(.test_files | join(", ")) (locked by this approval)" else empty end),
    "Scope:  \(.scope | join(", "))",
    "Hashes: \(.hashes | to_entries | map("\(.key) \(.value)") | join(", "))"')"
  n4="$(od -An -N4 -tu4 /dev/urandom | tr -d ' \n')"
  new_code="$(printf '%06d' $(( n4 % 1000000 )))"
  salt="$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
  ( umask 077; mkdir -p "$pending_dir"
    jq -n --arg h "$(printf '%s' "$salt$new_code" | sha)" --arg s "$salt" --arg d "$digest" \
      --argjson e $(( now + APPROVE_TTL )) '{code_hash: $h, salt: $s, digest: $d, expires: $e, tries: 0}' > "$pending" )
  approve_say "You are about to approve (nothing was sent to the agent):

$summary

To confirm, type within 10 minutes:
  $words_shown $new_code"
fi

# Step 2: check the code, then record the approval.
if [ ! -f "$pending" ]; then
  approve_say "No pending approval for \"$words_shown\" (it expired or was never started). Type \"$words_shown\" first. Nothing was sent to the agent."
fi
expires="$(jq -r '.expires' "$pending" 2>/dev/null || echo 0)"
if [ "$now" -gt "${expires:-0}" ]; then
  rm -f "$pending"
  approve_say "The code for \"$words_shown\" expired. Type \"$words_shown\" again for a new one. Nothing was sent to the agent."
fi
salt="$(jq -r '.salt' "$pending")"
if [ "$(printf '%s' "$salt$code" | sha)" != "$(jq -r '.code_hash' "$pending")" ]; then
  tries=$(( $(jq -r '.tries' "$pending") + 1 ))
  if [ "$tries" -ge "$APPROVE_TRIES" ]; then
    rm -f "$pending"
    approve_say "Wrong code, $APPROVE_TRIES times: the code is cancelled. Type \"$words_shown\" again for a new one. Nothing was sent to the agent."
  fi
  ( umask 077; jq --argjson t "$tries" '.tries = $t' "$pending" > "$pending.tmp" && mv "$pending.tmp" "$pending" )
  approve_say "Wrong code for \"$words_shown\" (tries left: $(( APPROVE_TRIES - tries ))). Nothing was sent to the agent."
fi
digest="$(jq -r '.digest' "$pending")"
rm -f "$pending"
if ! out="$(cd "$rdd_project_dir" && "$py" "$APPROVE_PY" "$unit" ${py_args[@]+"${py_args[@]}"} --via prompt --expect-digest "$digest" 2>&1 >/dev/null)"; then
  approve_say "Not approved: ${out#approve: }
Nothing was sent to the agent."
fi
approve_say "Approved: \"$words_shown\" is recorded (${out#approve: }).
Nothing was sent to the agent. Tell it to continue when you're ready."
