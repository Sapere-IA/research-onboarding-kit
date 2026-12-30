# Hook wiring snippets per harness

Examples only. **Nothing here is active until the researcher approves it and it is written into the harness's hook file.** Copy the chosen scripts into `<harness-dir>/hooks/`, adapt paths and matchers, and verify event and tool names against the installed harness version. The scripts are identical in every harness (`hooks-policy.md`, "Hook contract"); only the wiring differs.

Two tiers: **advisory** (enable first) and **blocking** (opt-in, once the loop is trusted). Verdict confirmation (gate 2) has no hook: it stays a human decision.

## Claude Code — `.claude/settings.json`

Hooks run in the session's current directory, which changes when the agent runs `cd`. So every path starts with `${CLAUDE_PROJECT_DIR}`, passed through `args` (no shell, so spaces in the path are safe).

### Advisory tier

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/suggest-card.sh"], "timeout": 30 },
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/frozen-path-warning.sh"], "timeout": 30 },
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/smoke-test-reminder.sh"], "timeout": 30 }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/post-results-reminder.sh"], "timeout": 30 }
        ]
      }
    ]
  }
}
```

### Compaction reminder (advisory)

```json
{
  "hooks": {
    "PreCompact": [
      {
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/compaction-reminder.sh"], "timeout": 30 }
        ]
      }
    ],
    "SessionStart": [
      {
        "matcher": "compact",
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/compaction-reminder.sh"], "timeout": 30 }
        ]
      }
    ]
  }
}
```

### Blocking tier

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/block-unapproved-launch.sh"], "timeout": 30 },
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/block-frozen-writes.sh"], "timeout": 30 }
        ]
      }
    ]
  }
}
```

### Approval by word (mutating, opt-in)

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/approve-by-word.sh"], "timeout": 30 }
        ]
      }
    ]
  }
}
```

`UserPromptSubmit` has no matcher; the script passes every message that isn't an approval phrase. It also fires on prompts no human typed (scheduled tasks, `/loop`, subagent reports, other sessions), which is why approval takes two steps. Pair it with deny rules on nested headless runs (`Bash(claude -p*)`, `Bash(claude --print*)`), which would show the agent the code (`reference/deny-rules.md`).

### Check at the end of each turn (blocking, opt-in)

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/on-stop.sh"], "timeout": 600 }
        ]
      }
    ]
  }
}
```

`on-stop.sh` runs `scripts/check.sh record`, or `all` in cloud sessions (`CLAUDE_CODE_REMOTE=true`). To run `all` locally too, the researcher adds `"env": { "RDD_CHECK_ALL": "1" }` to their own `.claude/settings.local.json`, knowing hooks run outside the sandbox. Keep `check.sh` under 10 minutes, or move slow checks to CI.

Results usually land through the run itself, not an agent edit: `post-results-reminder.sh` fires only when the agent writes under `results/`. Add `"Bash"` to a matcher only if the team wants the guards on shell commands too (the scripts then see `rdd_command`, not a file path, and allow).

## Codex CLI — `.codex/hooks.json` or `[hooks]` in `.codex/config.toml`

Same events, payload and exit codes as Claude Code, but a different command form: Codex documents no `args` field and no project-directory variable, and it runs hooks in the session's directory, which may be a subfolder. So each command finds the git root, and passes it as `RDD_PROJECT_DIR` so the script reads the right `experiments/`. In TOML:

```toml
[[hooks.PreToolUse]]
matcher = "Edit|Write"

[[hooks.PreToolUse.hooks]]
type = "command"
command = 'root="$(git rev-parse --show-toplevel)" && RDD_PROJECT_DIR="$root" bash "$root/.codex/hooks/block-unapproved-launch.sh"'
timeout = 30
```

Use the same command for every other script, changing only the file name. In `.codex/hooks.json`, take the event structure from the Claude Code snippets, replace `command` and `args` with this one string, and escape its double quotes. On Windows, set `commandWindows` to a command that runs the script in Git Bash (verify).

Check at the end of each turn: `[[hooks.Stop]]` running `on-stop.sh`, `timeout = 600` (verify that Codex sends the agent back on exit 2 and shows `systemMessage` to the human).

Approval by word: `[[hooks.UserPromptSubmit]]` with the same command form for `approve-by-word.sh` (no matcher). Verify that the block message reaches only the human and how it behaves under `codex exec`; deny `codex exec` for the agent (`reference/deny-rules.md`).

Compaction reminder: wire `compaction-reminder.sh` only to `[[hooks.SessionStart]]` with `matcher = "compact"`; Codex ignores plain text from `PreCompact`.

Project hooks load only after the project is trusted; the researcher reviews them with `/hooks` on first start.

## Cursor — `.cursor/hooks.json`

Set `RDD_HOOK_OUTPUT=cursor` for JSON denies (exit 2 also blocks); advisory hooks after an edit use `plain`.

The paths are relative on purpose: Cursor runs project hooks from the project root (verify against the installed version).

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      { "matcher": "Write", "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/suggest-card.sh" },
      { "matcher": "Write", "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/frozen-path-warning.sh" },
      { "matcher": "Write", "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/smoke-test-reminder.sh" },
      { "matcher": "Write", "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/block-unapproved-launch.sh" },
      { "matcher": "Write", "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/block-frozen-writes.sh" }
    ],
    "afterFileEdit": [
      { "command": "RDD_HOOK_OUTPUT=plain bash .cursor/hooks/post-results-reminder.sh" }
    ]
  }
}
```

Approval by word: add `"beforeSubmitPrompt": [ { "command": "RDD_HOOK_OUTPUT=cursor bash .cursor/hooks/approve-by-word.sh" } ]` (it answers `{"continue": false, "user_message": …}`). Verify the event and its `prompt` field against the installed Cursor version.

Drop the two `block-*` lines for the advisory tier. `CURSOR_PROJECT_DIR` is picked up by the adapter.

## Antigravity — `.agents/hooks.json`

Matches Antigravity tool names and expects a stdout JSON decision: set `RDD_HOOK_OUTPUT=antigravity`.

Antigravity resolves relative command paths from the folder that holds `hooks.json`, so `./hooks/` is `.agents/hooks/`. Its docs show this with `node ./scripts/…`, not `bash`: verify that a blocking hook really denies a write before relying on it.

```json
{
  "rdd-harness": {
    "PreToolUse": [
      {
        "matcher": "write_to_file|replace_file_content|multi_replace_file_content",
        "hooks": [
          { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/suggest-card.sh", "timeout": 10 },
          { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/frozen-path-warning.sh", "timeout": 10 },
          { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/smoke-test-reminder.sh", "timeout": 10 },
          { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/block-unapproved-launch.sh", "timeout": 10 },
          { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/block-frozen-writes.sh", "timeout": 10 }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "write_to_file|replace_file_content|multi_replace_file_content",
        "hooks": [ { "type": "command", "command": "RDD_HOOK_OUTPUT=antigravity bash ./hooks/post-results-reminder.sh", "timeout": 10 } ]
      }
    ]
  }
}
```

The project directory comes from the payload's `workspacePaths[0]`. Antigravity has no prompt-submit event, so approval is by command only (`python scripts/approve.py <ID>`).

## OpenCode — `.opencode/plugins/rdd-hooks.js`

OpenCode runs JavaScript plugins, not shell hooks. This plugin calls the same scripts through the explicit-override interface (no stdin); a non-zero exit blocks the tool call.

```js
// .opencode/plugins/rdd-hooks.js — forwards RDD hook scripts (adapt paths and the lists below)
import { execFileSync } from "node:child_process"

const HOOKS = ".opencode/hooks"     // under the project directory
const BLOCKING = ["block-unapproved-launch.sh", "block-frozen-writes.sh"]     // empty for the advisory tier
const ADVISORY_BEFORE = ["suggest-card.sh", "frozen-path-warning.sh", "smoke-test-reminder.sh"]
const run = (script, env, directory) => {
  try {
    const out = execFileSync("bash", [`${directory}/${HOOKS}/${script}`], {
      cwd: directory, env: { ...process.env, RDD_PROJECT_DIR: directory, RDD_HOOK_OUTPUT: "plain", ...env },
      stdio: ["ignore", "pipe", "pipe"],
    })
    return { ok: true, out: String(out) }
  } catch (e) {
    return { ok: false, out: String(e.stderr || e.message) }
  }
}

export const RddHooks = async ({ directory }) => ({
  "tool.execute.before": async (input, output) => {
    if (!["write", "edit"].includes(input.tool)) return
    const env = { RDD_HOOK_FILE: output.args.filePath }
    for (const s of ADVISORY_BEFORE) run(s, env, directory)
    for (const s of BLOCKING) {
      const r = run(s, env, directory)
      if (!r.ok) throw new Error(r.out)
    }
  },
  "tool.execute.after": async (input, output) => {
    if (["write", "edit"].includes(input.tool)) run("post-results-reminder.sh", { RDD_HOOK_FILE: output.args?.filePath }, directory)
  },
})
```

OpenCode can't reject a prompt, so `approve-by-word.sh` isn't wired here: approval is by command only. Verify tool names (`write`, `edit`) and argument keys (`filePath`) against the installed OpenCode version. Advisory text from `plain` mode goes to the plugin's stderr.

## Notes

- Advisory hooks never block. Blocking hooks deny through `rdd_block`.
- All hooks fail open when `jq` is missing. Fail-closed needs explicit, recorded approval (`decisions/`).
- A wrong script path usually fails without blocking anything, so a blocking hook looks enabled but isn't. After wiring one, try a write it should deny, also from a subfolder.
- The `NAME=value bash …` form needs a POSIX shell. Where the harness runs hooks through `cmd.exe` or PowerShell (Windows), wrap it: `bash -c "NAME=value bash …"`.
- Keep matchers narrow: an over-broad blocking hook stops legitimate work.
- Record the harness, its version and the enabled hooks in `decisions/answers.md`.
