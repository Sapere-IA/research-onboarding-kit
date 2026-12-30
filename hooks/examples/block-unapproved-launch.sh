#!/usr/bin/env bash
set -euo pipefail

# BLOCKING hook (opt-in; PreToolUse on file writes/edits). Refuses to create or
# edit a config or launcher whose experiment has no `start` record in
# experiments/<ID>/approval.json. Enforces gate 1: no run artifacts before the
# researcher approves the card. The registry and the card's status are not
# trusted: the agent writes both.
# The experiment is the one whose ID starts the file's basename, longest match
# first, as in scripts/check_record.py (configs/E012_x.yaml and
# configs/E012_x-eval.yaml -> E012_x).
# It does not compare the approved hashes with the card; scripts/check.sh does.
# Fails OPEN when jq is missing (warns and allows).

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
rdd_event="${rdd_event:-PreToolUse}"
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

# Path relative to the project root, so "launchers/x.sh" and "/abs/proj/launchers/x.sh" match alike.
rel="${rdd_file#"$rdd_project_dir"/}"
rel="${rel#./}"

case "$rel" in
  configs/*|*/configs/*|launchers/*|*/launchers/*) ;;
  *) exit 0 ;;
esac
if ! command -v jq >/dev/null 2>&1; then
  echo "RDD hook warning: jq not found; cannot enforce the launch-approval guard." >&2
  exit 0
fi

base=$(basename "$rel")
id=""
for card in "$rdd_project_dir"/experiments/*/card.md; do
  [ -f "$card" ] || continue
  unit=$(basename "$(dirname "$card")")
  case "$base" in
    "$unit"*) if [ "${#unit}" -gt "${#id}" ]; then id="$unit"; fi ;;
  esac
done
[ -n "$id" ] || rdd_block "Blocked by RDD policy: '$rel' belongs to no experiment card. Configs and launchers are named after their experiment ID: draft experiments/<ID>/card.md and get it approved (gate 1) before building run artifacts."

how="The researcher approves it by typing \`approve $id\` as the whole message (where the approval hook is installed), or by running: python scripts/approve.py $id. Stop and ask; never write approval.json or run approve.py yourself."
approval="$rdd_project_dir/experiments/$id/approval.json"
[ -f "$approval" ] || rdd_block "Blocked by RDD policy: experiment '$id' has no approval record, so no config, launcher or run yet (gate 1). $how"

# Any malformed record makes the whole file untrusted, as in check_record.py.
state=$(jq -r --arg id "$id" '
  if type != "array" then "malformed"
  elif all(.[]; type == "object" and .unit == $id
      and (.kind == "human" or .kind == "pre-authorized")
      and (.gate | type == "array" and length > 0 and all(.[]; . == "start" or . == "claim")))
  then (if any(.[]; .gate | index("start")) then "approved" else "missing" end)
  else "malformed" end' "$approval" 2>/dev/null | tr -d '\r') || state="malformed"
case "$state" in
  approved) ;;
  missing) rdd_block "Blocked by RDD policy: experiments/$id/approval.json has no \`start\` record, so no config, launcher or run yet (gate 1). $how" ;;
  *) rdd_block "Blocked by RDD policy: experiments/$id/approval.json is not a valid list of approval records for '$id'. Only the researcher fixes it: stop and report this (scripts/check.sh record gives the details)." ;;
esac

# A launcher also needs every module the card names to be done, with a current approval.
case "$rel" in launchers/*|*/launchers/*) ;; *) exit 0 ;; esac
grep -Eqi '^##[[:space:]]+modules[[:space:]]*$' "$rdd_project_dir/experiments/$id/card.md" || exit 0
py=$(command -v python3 || command -v python || true)
if [ -z "$py" ] || [ ! -f "$rdd_project_dir/scripts/check_record.py" ]; then
  rdd_block "Blocked by RDD policy: can't check the modules experiment '$id' depends on (needs Python 3 and scripts/check_record.py). Stop and report this."
fi
if ! problems=$("$py" "$rdd_project_dir/scripts/check_record.py" --root "$rdd_project_dir" --launch "$id" 2>&1); then
  rdd_block "Blocked by RDD policy: experiment '$id' can't launch yet, because a module it depends on isn't ready.
$problems"
fi
exit 0
