#!/usr/bin/env bash
set -euo pipefail

# BLOCKING hook (opt-in; Stop event: Claude Code `Stop`; Codex `Stop`, verify). Runs the
# project's check script when the agent is about to end its turn (guide §6):
#   - `scripts/check.sh record` always; `check.sh all` when remote (CLAUDE_CODE_REMOTE=true)
#     or when the researcher opted in (RDD_CHECK_ALL=1; `all` runs project code, unsandboxed);
#   - check exit 1 (the agent can fix it): the last 80 lines on stderr, then exit 2, which
#     sends the agent back to fix it. At most 3 tries per session; then exit 0 with a message
#     (failing open is reported, not hidden: CI still fails and branch rules block the merge);
#   - check exit 3 (blocked on the researcher): exit 0, and the researcher sees what to do
#     (the approval phrase and the approve.py command). No try is spent;
#   - check exit 0: exit 0, and the try counter is cleared.
# Its only write is the try counter, ${TMPDIR:-/tmp}/rdd-check-<session_id>.tries (hook
# bookkeeping, not project state). Output modes: `exit` (default; Claude Code, Codex) and
# `plain`. Cursor and Antigravity have no verified stop-and-send-back shape: there the hook
# does nothing, and CI runs the same checks.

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
rdd_event="${rdd_event:-Stop}"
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

max_tries=3

case "${RDD_HOOK_OUTPUT:-exit}" in
  exit|plain) ;;
  *) exit 0 ;;  # no verified Stop shape for this harness: CI runs the checks
esac

check="$rdd_project_dir/scripts/check.sh"
[ -f "$check" ] || exit 0

mode=record
if [ "${CLAUDE_CODE_REMOTE:-}" = true ] || [ "${RDD_CHECK_ALL:-0}" = 1 ]; then
  mode=all
fi

session_key=$(printf '%s' "$rdd_session" | tr -c 'A-Za-z0-9._-' '_')
tries_file="${TMPDIR:-/tmp}/rdd-check-${session_key}.tries"

# Message for the researcher only: Claude Code shows `systemMessage` to the user; the agent
# has already stopped and does not see it.
tell_human() {
  if [ "${RDD_HOOK_OUTPUT:-exit}" = exit ] && command -v jq >/dev/null 2>&1; then
    jq -n --arg m "$1" '{systemMessage: $m}'
  else
    printf '%s\n' "$1" >&2
  fi
}

set +e
out=$(cd "$rdd_project_dir" && bash "$check" "$mode" 2>&1)
code=$?
set -e

case "$code" in
  0)
    rm -f "$tries_file"
    exit 0
    ;;
  1)
    tries=0
    if [ -f "$tries_file" ]; then
      tries=$(tr -cd '0-9' < "$tries_file")
      tries=${tries:-0}
    fi
    tries=$((tries + 1))
    if [ "$tries" -gt "$max_tries" ]; then
      tell_human "RDD check: scripts/check.sh $mode still fails after $max_tries tries in this session; the hook let the agent stop. The PR must list the failing checks; CI fails until they are fixed.

$(printf '%s\n' "$out" | tail -n 40)"
      exit 0
    fi
    printf '%s\n' "$tries" > "$tries_file"
    printf '%s\n' "$out" | tail -n 80 >&2
    echo "RDD check: scripts/check.sh $mode failed (try $tries of $max_tries). Fix the failures above. Don't work around a check (never edit the check, its inputs or the approval records to make it pass); if something blocks you, stop and say what it is." >&2
    exit 2
    ;;
  *)
    if [ "$code" -ne 3 ]; then
      out="scripts/check.sh exited $code (expected 0, 1 or 3).
$out"
    fi
    tell_human "RDD check: blocked on the researcher (scripts/check.sh $mode). The agent has stopped. Do what the lines below say (type the approval phrase in the chat, or run the approve.py command), then ask the agent to continue.

$(printf '%s\n' "$out" | tail -n 40)"
    exit 0
    ;;
esac
