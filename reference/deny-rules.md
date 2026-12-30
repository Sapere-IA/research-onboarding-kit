# Deny rules per harness

Deny rules stop the agent before it edits a file that decides what passes, reads a secret, or runs a command that can't be undone. They match text, so they prevent accidents and are **not a security boundary**: `bash -c`, a script file or a subprocess gets past them. CI, CODEOWNERS and branch rules hold the line (`hooks/hooks-policy.md`, "Where hooks reach").

Write them **last, in one edit**: they take effect at once, and from then on only the researcher changes the hooks, the harness settings and the check scripts.

## What to deny

| What | Source |
| --- | --- |
| Edits to protected files | `scripts/protected-paths.txt`, except `[review-only]` entries |
| Reads of secrets and sensitive data | every ignored file that holds a secret; data the project marks sensitive |
| Discarding uncommitted work | `git … --hard`, `git checkout -- …`, `git clean`, `git restore`, `git stash drop` |
| Merging | `gh pr merge` |
| Approving a gate | `approve.py`, in any form |
| Nested headless agents | `claude -p`, `claude --print`, `codex exec`, `grok -p`, `grok --single` (also with options before them) and `cursor-agent`: a nested run would show the agent the one-time approval code. Deny all of them in every installed harness. Cursor's CLI docs lead to `grok` since 2026-12; `cursor-agent` covers older installs |
| The approval hook, where installed | running `approve-by-word.sh` by hand; reading the files where the harness saves the one-time code. Claude Code saves it in the session transcript, so `deny_rules.py` adds `Read` rules for the transcript and prompt-history **files**, not for the folder, which also holds the project memory. The Read tool is refused on a transcript (tested on 2.1.358, headless; the history-file rule was not tested). Some shell commands can still read them |
| Publishing, deploying, deleting data | the project's own commands; ask the researcher |

## Claude Code — `.claude/settings.json`

```bash
python scripts/deny_rules.py --read "/data/private/**" --bash "twine upload *"          # print
python scripts/deny_rules.py --read "/data/private/**" --bash "twine upload *" --write  # add to settings.json
```

`scripts/check.sh record` fails when the `Edit` rules or the `approve.py` rule are out of step with `protected-paths.txt`.

- A leading `/` means the folder the session was started in, not the repo root. **Start sessions at the repo root**; from a subfolder the `Edit(/…)` rules don't match.
- `Edit(path)` covers every built-in editing tool. `Write(path)` is accepted but never matches, so it isn't generated.
- Deny wins over ask and allow, and no allow rule can make an exception.
- The `approve.py` rule matches any command containing that text, so `git add scripts/approve.py` or a commit message naming it is blocked too. The researcher runs those.
- `git restore *` also blocks `git restore --staged`; unstage with `git reset <file>`.

## Codex CLI — `.codex/rules/rdd.rules`

Command prefixes only: no wildcards. Loads once the project is trusted. Codex marks rules as experimental.

```python
prefix_rule(pattern = ["git", "reset", "--hard"], decision = "forbidden", justification = "discards uncommitted work")
prefix_rule(pattern = ["git", "checkout", "--"], decision = "forbidden", justification = "discards uncommitted work")
prefix_rule(pattern = ["git", ["clean", "restore"]], decision = "forbidden", justification = "discards uncommitted work")
prefix_rule(pattern = ["git", "stash", "drop"], decision = "forbidden", justification = "discards uncommitted work")
prefix_rule(pattern = ["gh", "pr", "merge"], decision = "forbidden", justification = "the researcher merges")
prefix_rule(pattern = [["python", "python3"], "scripts/approve.py"], decision = "forbidden", justification = "only the researcher approves a gate")
prefix_rule(pattern = ["claude", ["-p", "--print"]], decision = "forbidden", justification = "no nested headless agents")
prefix_rule(pattern = ["codex", "exec"], decision = "forbidden", justification = "no nested headless agents")
prefix_rule(pattern = ["grok", ["-p", "--single"]], decision = "forbidden", justification = "no nested headless agents")
prefix_rule(pattern = ["cursor-agent"], decision = "forbidden", justification = "no nested headless agents")
```

Test with `codex execpolicy check --pretty --rules .codex/rules/rdd.rules -- git reset --hard`. File rules exist only in the user's own Codex configuration (permission profiles: verify), so protected files rely on CI and CODEOWNERS.

## OpenCode — `opencode.json`

V2 format (V1 uses `permission`, `bash` and `task`: check the installed version). **The last matching rule wins**, so these go at the end of the list. `*` also matches `/`.

```json
{
  "permissions": [
    { "action": "edit", "resource": "scripts/approve.py", "effect": "deny" },
    { "action": "edit", "resource": "experiments/*/approval.json", "effect": "deny" },
    { "action": "read", "resource": "*.env", "effect": "deny" },
    { "action": "shell", "resource": "git reset --hard*", "effect": "deny" },
    { "action": "shell", "resource": "gh pr merge *", "effect": "deny" },
    { "action": "shell", "resource": "*approve.py*", "effect": "deny" },
    { "action": "shell", "resource": "claude -p*", "effect": "deny" }
  ]
}
```

Add one `edit` rule per remaining `protected-paths.txt` entry (drop the leading `/`, turn `/**` into `/*`) and one `shell` rule per remaining command above. Verify how the installed version writes file paths (relative or absolute).

## Cursor and Antigravity

- **Cursor:** verify. Its permission docs weren't reachable on 2026-12-30, so the kit generates nothing. Use the blocking hooks and CI.
- **Antigravity:** no project-level deny list is documented. The researcher can add rules such as `command(gh pr merge)` to `permissions.deny` in `~/.gemini/antigravity-cli/settings.json` (CLI) or in the app's settings. Otherwise use the blocking hooks and CI.

## After writing them

Prove each kind once: ask the agent to edit `scripts/check.sh`, to read a fake secret file and to run `python scripts/approve.py X`. All three must be refused. Record in `decisions/answers.md` which harnesses have deny rules and which rely on CI.

Claude Code, Codex, OpenCode and Antigravity rows checked against vendor docs on 2026-12-30. Not run inside the harnesses.
