# Hooks policy for the RDD harness

Hooks enforce parts of the experiment loop deterministically, whether or not the agent remembers the rules. The RDD gates protect two things: **launches** and **claims**. The hooks reinforce the launch side (card approval, smoke test, frozen artifacts). The claim side (verdict confirmation, gate 2) stays a human decision by design and has **no hook substitute**.

**Do not enable hooks without explicit researcher approval.**

## Harness support

Hook support differs per harness (`reference/harness-primitives.md`):

| Harness | Hook mechanism | Kit support |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` → `hooks` (`PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `PreCompact`, `SessionStart`) | Full: scripts + wiring snippets |
| Codex CLI | `.codex/hooks.json` or `[hooks]` in `.codex/config.toml`; same events, payload and exit codes as Claude Code; loads once the project is trusted | Full: same scripts and events as Claude Code, with its own command form (`Stop`: verify) |
| Cursor | `.cursor/hooks.json` (`preToolUse`, `afterFileEdit`) | Full: scripts read Cursor payloads; `RDD_HOOK_OUTPUT=cursor` for JSON denies. No Stop hook (CI runs the checks) |
| Antigravity | `.agents/hooks.json` (`PreToolUse`, `PostToolUse`; tools `write_to_file`, `replace_file_content`) | Full: scripts read `toolCall` payloads; `RDD_HOOK_OUTPUT=antigravity`. No Stop hook (CI runs the checks) |
| OpenCode | JavaScript plugins in `.opencode/plugins/` (`tool.execute.before/after`); no shell hooks | Via a small plugin that calls the same scripts |
| Other | none | Nothing installed; rules stay in `AGENTS.md` and the skill (the kit's default posture) |

The hook **scripts are the same file in every harness**; only the wiring differs (`settings-snippets.md`).

## Where hooks reach

**Hooks don't run in every session. CI is the only enforced layer that does.** Every gate check that matters must also run in CI (`scripts/check.sh all`); hooks give earlier feedback and don't replace it.

For Claude Code (*verify*: not confirmed, test it before relying on it):

| Layer | Local interactive | Local headless (`-p`) | Cloud session, one repo | Cloud session, several repos | Cloud Project thread | PR / CI |
| --- | --- | --- | --- | --- | --- | --- |
| Instruction file (`AGENTS.md`) | yes | yes; not with `--bare` | yes | not at start, or only once a file there is touched (verify) | yes | n/a |
| Skills in the repo | yes | yes; not with `--bare` | yes | verify | usually | n/a |
| Hooks in the repo | yes | yes, even in a folder never trusted; not with `--bare` | yes, until a repo is added | **no** | **no** | n/a |
| Deny rules in the repo | yes | yes | yes, until a repo is added | **no** | **no** | n/a |
| User settings (personal deny rules, sandbox, auto mode) | yes | yes | **no** | **no** | **no** | n/a |
| OS sandbox | if enabled in user settings | same | the cloud machine is the boundary | same | same | n/a |
| Approval by word (`approve-by-word.sh`) | yes | no: nobody is there to type the code (by design) | yes, if repo hooks run there (verify) | **no**: run `approve.py` in a local checkout | **no**: run `approve.py` in a local checkout | n/a |
| CI checks, CODEOWNERS, branch rules | yes | yes | yes | yes | yes | yes |

Checked against the Claude Code docs on 2026-12-30, not run. A Project thread run as a Remote Control session uses that machine's hooks and rules. Start local sessions at the repo root: the shared settings file is read from the session's working directory, and a leading `/` in a path rule anchors there.

CI and branch rules reach a session when its work is pushed as a PR, and they block the merge only if the branch requires them (`reference/ci-and-branch-rules.md`).

Other harnesses: assume hooks run only in local sessions where the project is trusted, until you have tested headless and cloud runs.

Hooks run outside the sandbox, even when the sandbox is on. That is why `on-stop.sh` runs the project's own tests locally only if the researcher opts in.

## Hook contract

Every kit hook starts with the same adapter block (between `# ---- RDD hook adapter` and `# ---- end RDD hook adapter ----`). It provides these values, explicit overrides first:

| Value | Explicit override | Read from the payload on stdin |
| --- | --- | --- |
| `rdd_project_dir` | `RDD_PROJECT_DIR`, else `CLAUDE_PROJECT_DIR`, else `CURSOR_PROJECT_DIR` | `.cwd` or `.workspacePaths[0]`; else the current directory |
| `rdd_file` | `RDD_HOOK_FILE`, else the first argument | `.tool_input.file_path`, `.file_path` (Cursor), `.toolCall.args.TargetFile` (Antigravity) |
| `rdd_command` | `RDD_HOOK_COMMAND` | `.tool_input.command`, `.command`, `.toolCall.args.CommandLine` |
| `rdd_content` | `RDD_HOOK_CONTENT` | `.tool_input.content` / `.new_string`, Cursor `.edits[]`, Antigravity `CodeContent` |
| `rdd_tool` | `RDD_HOOK_TOOL` | `.tool_name` or `.toolCall.name` |
| `rdd_session` | `RDD_HOOK_SESSION` | `.session_id` or `.conversationId`; default `no-session` |
| `rdd_event` | `RDD_HOOK_EVENT` | `.hook_event_name`; default per script |

Two output helpers, formatted per `RDD_HOOK_OUTPUT`:

| `RDD_HOOK_OUTPUT` | `rdd_block "<reason>"` (deny) | `rdd_context "<text>"` (advisory) | Use for |
| --- | --- | --- | --- |
| `exit` (default) | reason on stderr, exit 2 | `hookSpecificOutput.additionalContext` JSON on stdout | Claude Code, Codex; Cursor also honors exit 2 |
| `cursor` | `{"permission": "deny", …}` on stdout | `{"permission": "allow", "agent_message": …}` | Cursor |
| `antigravity` | `{"decision": "deny", "reason": …}` on stdout | text on stderr | Antigravity |
| `plain` | reason on stderr, exit 2 | text on stderr | OpenCode plugin, wrappers, manual runs |

Rules for adding or adapting a hook:

- Keep the adapter block byte-identical across scripts (CI checks it); put project logic below it and use only the `rdd_*` values.
- Explicit overrides win, so any script runs without stdin: `RDD_HOOK_FILE=launchers/E012_x.sh bash block-unapproved-launch.sh`.
- Block only through `rdd_block`, never `exit 2` directly, so the wiring's output format applies. Two exceptions:
  - `approve-by-word.sh`: its blocks go to the human only (`approve_say`), because `rdd_block`'s Cursor form also tells the agent, and the one-time code must never reach the agent;
  - `on-stop.sh`: a Stop event has no tool call to deny, so it sends the agent back with `exit 2` and stderr, and speaks to the human through `systemMessage`. It runs only with `RDD_HOOK_OUTPUT` `exit` or `plain`, and does nothing otherwise.
- Fail open when `jq` is missing (allow, warn where useful), unless the team explicitly accepts fail-closed.
- Verify event and payload field names against the installed harness version before enabling.

## Environment requirements

The scripts are bash and use `jq` to read hook payloads, `experiments/registry.json`, `experiments/<ID>/approval.json` and `data/frozen-manifest.json`. `approve-by-word.sh` and `on-stop.sh` also need Python 3 (they run `scripts/approve.py` and `scripts/check.sh`). On Windows: Git Bash (or WSL) plus `jq` on `PATH`.

## Safety classification

- **Advisory** — observes and suggests. Never blocks, never writes. Safe to enable first.
- **Blocking** — can stop a tool call, or send the agent back when it ends its turn. Enable once the rule is trusted. Writes nothing, with one exception: `on-stop.sh` keeps a try counter in `${TMPDIR:-/tmp}/rdd-check-<session_id>.tries` (hook bookkeeping, not project state). Apart from the approval hook, that counter is the only write a blocking hook may make.
- **Mutating** — changes files or state. The kit ships one, `approve-by-word.sh`, off by default. It writes only:
  - `<unit-dir>/approval.json`, by running `scripts/approve.py --via prompt` after the human typed the phrase and its code;
  - a pending file per project, unit and phrase in `${TMPDIR:-/tmp}/rdd-approve/` (mode 600: the code's salted hash, the bar digest, a 10-minute expiry, the wrong tries), deleted on success, expiry or the third wrong code.

  This list is the hook's README: the installer shows both writes to the researcher when it offers the hook. Adding another mutating hook needs explicit opt-in and the same kind of list, naming every side effect.
- **Dangerous** — touches external systems, credentials, git history, clusters or sensitive data. **The kit ships none and recommends against them.**

## The kit's example hooks

All are **examples, disabled by default**. Installing the kit enables none.

| Hook | Class | Behavior |
| --- | --- | --- |
| `suggest-card.sh` | Advisory | Edit to `configs/` or `launchers/` with no approved card for that ID: reminds to draft and approve `experiments/<ID>/card.md`. |
| `frozen-path-warning.sh` | Advisory | Write to a frozen-manifest path: warns. |
| `smoke-test-reminder.sh` | Advisory | Launcher written for an ID with no `smoke_passed`: reminds to run the smoke test first. |
| `post-results-reminder.sh` | Advisory | File lands under `results/<ID>/`: reminds to fill Results and Runs from real outputs, update the registry, run the skeptic and re-render. |
| `compaction-reminder.sh` | Advisory | Around compaction, on two events. `PreCompact`: the agent can't act there, so the text asks the summary to list what isn't written to a file yet (Claude Code; Codex ignores it). `SessionStart` with matcher `compact`: tells the agent to re-read the files and write down what the summary lists as unwritten (Claude Code, Codex). From the vendors' docs, not run. Cursor: hook docs not readable on 2026-12-30, so not wired; Antigravity and OpenCode: not wired. |
| `block-unapproved-launch.sh` | Blocking (opt-in) | Denies writes to `configs/<ID>*` or `launchers/<ID>*` unless `experiments/<ID>/approval.json` holds a `start` record (gate 1). A launcher also needs every module in the card's `## Modules` to be `done` with a current approval (Python 3). It ignores the registry and the card's status, which the agent writes. Denies when the file matches no card or the approval file is malformed. It doesn't compare the approved hashes with the card: `scripts/check.sh record` does. |
| `block-frozen-writes.sh` | Blocking (opt-in) | Denies writes under any non-retired frozen path. |
| `on-stop.sh` | Blocking (opt-in) | Stop event. Runs `scripts/check.sh record` (`all` when remote, `CLAUDE_CODE_REMOTE=true`, or when the researcher sets `RDD_CHECK_ALL=1`, knowing hooks run unsandboxed). Check exit 1: sends the agent back with the last 80 lines and "don't work around a check", at most 3 tries per session, then lets it stop with a message to the researcher (the PR lists the failing checks; CI still fails). Check exit 3: lets the agent stop and shows the researcher what to do (the approval phrase and the `approve.py` command); no try is spent. A pass clears the counter. Claude Code; Codex: verify; not Cursor, Antigravity or OpenCode, where CI runs the checks. |
| `approve-by-word.sh` | Mutating (opt-in) | Prompt-submit event. The human types `approve <ID>`, `approve claim <ID>` or `pre-authorize <ID>` as the whole message: the hook blocks it and shows only the human a summary, the scope, short hashes and a one-time code. The same phrase plus the code runs `scripts/approve.py … --via prompt`, which refuses if the bar changed in between. Both steps are blocked, so neither the phrase nor the code reaches the agent. Messages of at most four words that start with `approve` or `pre-authorize` but aren't a valid form are blocked with the correct phrases; longer messages pass. Needs Python 3 and `jq`; without them it blocks candidate messages and prints the `approve.py` command. Claude Code, Codex and Cursor only (OpenCode and Antigravity have no usable prompt event: command only). |

The experiment ID is the config/launcher basename without its extension (`configs/E012_frozen-encoder.yaml` → `E012_frozen-encoder`). `block-unapproved-launch.sh` also accepts a suffix after the ID (`configs/E012_frozen-encoder-eval.yaml`), as `scripts/check.sh` does; the longest matching card ID wins.

## What the hooks never do

- Confirm a verdict or declare a gate passed (`reference/human-in-the-loop-policy.md`). `approve-by-word.sh` records an approval only after the human typed the phrase and the code it showed them.
- Launch, delete or upload anything, or change any file other than the two `approve-by-word.sh` writes and the `on-stop.sh` try counter.
- Write the card, registry, notebook or memory.

## Recommended rollout

1. Install the scripts as examples; enable nothing.
2. Ask which hooks to enable; confirm bash and `jq` on every machine.
3. Check which kinds of session the project uses against "Where hooks reach"; where hooks don't run, rely on CI.
4. Enable the advisory tier first.
5. Add the blocking tier once the team trusts the loop. Try a write each hook should deny.

## Before enabling a hook, record

Harness and wiring file, event, matcher, command (including `RDD_HOOK_OUTPUT`), whether it blocks, which files it reads, and which false positives are acceptable — in `decisions/answers.md`.
