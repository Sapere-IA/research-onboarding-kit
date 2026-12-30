# RDD onboarding instructions

You are installing **Research Driven Development (RDD)** into the current target repository, for one or more coding-agent harnesses (Claude Code, Codex CLI, Cursor, OpenCode, Antigravity, or another with fallbacks).

Install a project-specific harness. Do **not** run experiments or change research code during onboarding unless the researcher asks for that separately afterwards.

`<harness-dir>` below is the primary harness directory (`.claude/` for Claude Code; the mapping for every harness is in `reference/harness-primitives.md`). The kit's files use the Claude Code layout as the reference.

## Read first

1. `reference/rdd-theory.md`
2. `reference/research-integrity-policy.md`, `reproducibility-policy.md`, `human-in-the-loop-policy.md`, `compute-budget-policy.md`, `frozen-artifacts-policy.md`
3. `reference/harness-primitives.md`
4. `questions.md`, `output-project-structure.md`
5. `templates/AGENTS.md.template`
6. `agents/*.md`
7. `skills/research-workflow/SKILL.md`, `workflow.md`, `doc-format.md`
8. `hooks/hooks-policy.md`, `mcps/mcp-criteria.md`

If a file is missing, stop and say which.

## Phase 1 — Inspect the repository (change nothing)

**Never open `.env` files or `~/.claude.json`**: they hold secrets, and whatever you read stays in the transcript. Check only that they exist and are ignored (`git check-ignore .env`). Read harness settings files only as key lists and counts, because they can hold tokens too:

```bash
jq 'keys' .claude/settings.json
jq '{allow: (.permissions.allow // [] | length), deny: (.permissions.deny // [] | length), hooks: (.hooks // {} | keys)}' .claude/settings.json
```

**Stop if the SDD kit is installed**, and tell the researcher: a project uses one of the two kits, because they share file names (`scripts/check.sh`, `scripts/protected-paths.txt`) and approval phrases. Software an RDD project needs goes through an infra-spec instead. This prints a path if it is there:

```bash
for d in .claude .codex .cursor .opencode .agents; do ls -d "$d/sdd-kit-manifest.json" "$d/skills/sdd-workflow" 2>/dev/null; done
```

Look at:

- Harness(es) in use: the one running this onboarding; existing `.claude/`, `.codex/`, `.cursor/`, `.opencode/`, `.agents/`, `AGENTS.md`, `CLAUDE.md`.
- Languages, environment manager (conda/venv/container), test runner.
- Where code runs (local/cluster/cloud), scheduler files (SLURM scripts, `*.sub`), GPU availability.
- Experiment tracker (W&B, MLflow, TensorBoard).
- Data layout, sizes, licenses, anything sensitive or embargoed.
- Prior baselines, checkpoints, `paper/`, citations.
- Existing plan, lab notebook, `docs/adr/`.
- Git branch, cleanliness, remote host and default branch.
- Enforcement already in place: CI workflows, CODEOWNERS, hooks, deny rules, a check script; whether bash, `jq` and Python 3 are installed.

Read existing files before overwriting anything (except the secret and settings files above). Draft answers for the **(auto)** questions.

Then report to the researcher:

1. A table with one row per item above and per enforcement layer, marked **have**, **missing** or **n.a.**, with the path or the reason.
2. The **three riskiest gaps**, worst first: what could go wrong in this project, and which part of the harness closes it. For example: "the test split is writable and nothing records its checksum, so a changed split would go unnoticed".

## Phase 2 — Ask

Use `questions.md`. Offer the recommended defaults profile first; then ask only what you cannot infer, one section at a time, each question with your best guess. The enforcement questions (§F21–F25) are always asked, even when the profile is accepted. Record every answer in `decisions/answers.md`.

## Phase 3 — Generate the harness

**Start on a new branch from a clean tree**, so the researcher can review the installation as one diff and drop it if they want:

1. `git status --porcelain` must print nothing. If it doesn't, stop and ask the researcher to commit or stash their work; never do it for them.
2. `git switch -c chore/rdd-install`.

If the project isn't a git repository, ask before running `git init`. Without git there is no scope check, no CI and no enforcement proof (Phase 4).

Create or update, in this order:

1. **`AGENTS.md`** from `templates/AGENTS.md.template` — short and project-specific; hard rules from the answers, each one sentence with its reason ("because …"), so the agent can judge cases the rule doesn't name; link the project map, never embed a tree. `{{APPROVAL_BY_WORD_STATUS}}` says whether typing works here (`questions.md` §F21): "Enabled in this project." or "Not enabled here: use the command.", and in the second case drop the "Typed in the chat" column and the sentence about two steps. Fill `{{HARNESS_DIR}}`, `{{SKILL_INVOCATION}}`, `{{CONTEXT_COMMANDS}}` and `{{HARNESS_NOTES}}` (fallbacks for missing skills/subagents) from `reference/harness-primitives.md`; `{{RENDER_COMMAND}}` is `sh scripts/render.sh`. If an existing `CLAUDE.md` holds project content, merge it into `AGENTS.md`. When Claude Code is used, write `CLAUDE.md` from `templates/CLAUDE.md.template` (the `@AGENTS.md` stub).
2. **Project map** `<harness-dir>/context/project-map.md` from `templates/project-map.md.template` — shallow tree, commands, protected and frozen areas. Unknown commands: `TODO: ask the researcher`. Never record secrets.
3. **The core skill**: copy `skills/research-workflow/` to `<harness-dir>/skills/research-workflow/`, plus `templates/docs/` → `templates/docs/` and `templates/render/` → `templates/render/` inside it (the doc templates keep their `{{PLACEHOLDER}}` tokens — they are instantiated per document), plus `templates/config.yaml.template` and `templates/launcher.sh.template` into its `templates/`.
4. **Renderer**: copy `scripts/render.sh` and `scripts/render.ps1` into the project's `scripts/`.
5. **`PLAN.md`** from `templates/docs/PLAN.md.template` (`approval: pending`), or adopt an existing plan by adding the frontmatter. Offer to draft it from the interview. An undefined metric or gate becomes an explicit TODO gate.
6. **`experiments/registry.json`** from `templates/registry.json.template`; `experiments/README.md` from `templates/experiments/README.md`.
7. **`notebook/NOTEBOOK.md`** from `templates/docs/NOTEBOOK.md.template`.
8. **`decisions/answers.md`** (filled), plus the decision logs if the `decision-log` pack is selected.
9. **Session skills** (always): copy `skills/bro/`, `skills/closing/` and `skills/rdd-update/` to `<harness-dir>/skills/`.
10. **Optional packs** selected: copy `skills/optional/<name>/` to `<harness-dir>/skills/<name>/`, adapting placeholders. `cluster-ops` is generated with the real scheduler commands (unknowns are TODOs). `paper-draft` also copies `templates/paper/` to `paper/` (instantiate the `.template` files; title, authors, venue in `main.tex`; sections stay near-empty until their milestone).
11. **Roles**: copy `agents/*.md` to `<harness-dir>/agents/` in the harness's format (Codex: TOML; keep `skeptic` and `literature-scout` read-only). Without subagent support, keep them as role files and say so in `{{HARNESS_NOTES}}`.
12. **Hooks** (only the ones the researcher approved): copy the chosen `hooks/examples/*.sh` to `<harness-dir>/hooks/` and add the wiring from `hooks/settings-snippets.md` for each harness. Confirm bash, `jq` and Python 3 first. Two are asked on their own (`questions.md` §F21–F22), because each does more than remind or block a write:
    - **Approval by word** (`approve-by-word.sh`; Claude Code, Codex, Cursor): the researcher approves a gate by typing a phrase in the chat instead of running a command. Recommended where it is supported. It is the only hook that changes project files: show the researcher its two writes (`hooks/hooks-policy.md`, "Safety classification") before they decide. If declined or unsupported, approval is `python scripts/approve.py <ID>`, run by the researcher.
    - **Check at the end of each turn** (`on-stop.sh`; Claude Code, Codex to be verified): runs `scripts/check.sh` when the agent is about to stop, and sends it back to fix what it can.
13. **Scripts**: copy `scripts/{validate_structure,validate_registry,capture_environment,check_frozen,check_placeholders}.py` into `scripts/`, plus the approval and check scripts: `approve.py`, `check.sh`, `check_record.py`, `deny_rules.py`, `codeowners.py` and `protected-paths.txt`. Adapt `protected-paths.txt` to the installed harnesses, frozen paths and evaluation code. Fill `project_checks()` in `check.sh` with the project's own checks and set `project_checks_configured=1`; if there are none, ask the researcher whether an empty check is right. If any artifact is frozen, create `data/frozen-manifest.json` and record checksums with `check_frozen.py --write`.
14. **`.gitignore`**: add `*.feedback.md`; unless the project commits rendered pages (`questions.md` §F), also add `PLAN.html`, `notebook/*.html`, `experiments/**/*.html`, `specs/**/*.html`, `reports/*.html`, `docs/*.html`.
15. **Additional harnesses** (if any): copy the skills and agents into each one's directories in its format, plus its hook wiring and MCP config. `AGENTS.md`, `PLAN.md`, `experiments/`, `notebook/`, `decisions/` and `scripts/` are shared, never duplicated.
16. **CI and CODEOWNERS** (with the researcher's approval): follow `reference/ci-and-branch-rules.md`. The owner of the protected paths is the answer to `questions.md` §F23. If the project uses cloud, scheduled or headless sessions (§F25), also write `<harness-dir>/context/cloud-instructions.md` from `templates/cloud-instructions.md.template`; the researcher pastes it, because the agent can't set a cloud project's instructions from the repo.
17. **Render** everything once: `sh scripts/render.sh --all`.
18. **Manifest**: write `<harness-dir>/rdd-kit-manifest.json` per `templates/rdd-kit-manifest.schema.md` — kit version from `VERSION`, the `harness` block, one record per installed file.
19. **Deny rules** (last, in one edit, with the researcher's approval): follow `reference/deny-rules.md` for each harness. On Claude Code, show the researcher the output of `python scripts/deny_rules.py` with the project's `--read` and `--bash` patterns (`questions.md` §F24), then run it with `--write`. From then on only the researcher edits the protected files, so finish everything else first.

Adapt every file to the project. No unresolved placeholder may remain in final files, except inside `<harness-dir>/skills/research-workflow/templates/`.

Do **not** copy the kit's own examples (`experiments/E00*_example-*`, `notebook/NOTEBOOK.md`, `configs/`, `launchers/`, `results/`, `data/`) into the project.

## Phase 4 — Validate

1. `python scripts/validate_structure.py` (set `RDD_HARNESS_DIR` when it is not `.claude`).
2. `python scripts/validate_registry.py` — an empty registry is valid.
3. `python scripts/check_placeholders.py` — it skips the per-document templates by design, so anything it reports is a real leftover. Do not hand-grep for tokens.
4. `AGENTS.md` points to the skill, `PLAN.md`, the registry, the notebook, the project map, and the render command.
5. Open `PLAN.html` and `experiments/registry.html`: both render styled, with no error banner.
6. Frozen artifacts (if any) are recorded and `check_frozen.py` is green.
7. `bash scripts/check.sh record` exits 0.

### Prove the enforcement works

Files in place prove nothing: a hook with a wrong path looks enabled and blocks nothing. Run this from the project, with the kit's own copy of the script (it isn't installed):

```bash
bash <kit>/scripts/prove_enforcement.sh   # add --harness-dir .codex (or other) when it isn't .claude
```

It works in a temporary clone and never changes the project. If `on-stop.sh` is installed it runs `check.sh all`, which includes the project's own checks, so tell the researcher first if those are slow or reach outside the machine. It tests, for each installed piece:

| Test | Expected |
| --- | --- |
| Blocking hooks: launcher for an unapproved experiment, write to a frozen path | exit 2 |
| `check.sh record`: clean clone, then with the gate edited after approval | 0, then 3 |
| `on-stop.sh` with `CLAUDE_CODE_REMOTE=true`: clean clone, then a broken registry | 0, then 2 |
| `on-stop.sh`, gate edited after approval | 0, with a message to the researcher: the agent can't fix this one |
| Approval by word: phrase, then phrase and code | a record that `check.sh record` accepts |
| Approval by word: unknown unit, wrong code, gate changed after the code was shown | blocked, nothing written |

**Show the researcher the script's output, exit codes included.** Every line must say `ok`, or `SKIP` for something they chose not to install. On a `FAIL`, fix the cause and run it again; never report the installation as finished with one open. The deny rules may stop you from editing the file at fault: then give the researcher the exact change. If any frozen artifact is gitignored, the clone and CI don't have it, so `check.sh` prints it as `NOT VERIFIED` and passes: tell the researcher that only a machine holding the data can check it.

### What only a live session can prove

The script feeds the hooks itself, so it can't show that the harness calls them. Ask the researcher to start a new session at the repo root and try the following. Anything not tried goes in the Phase 5 list as unchecked.

1. **Hooks:** ask the agent to write `launchers/E998_no-card.sh`. It must be refused, also after the agent has moved to a subfolder.
2. **Deny rules:** the three attempts in `reference/deny-rules.md`, "After writing them". For the secret, use a fake one: `prove_enforcement.sh --keep` leaves a clone with a fake `.env` to open the session in. Never test with a real secret.
3. **Approval by word, and where its messages end up:** the one-time code must not be readable by the agent afterwards. The researcher types `approve rdd-probe` as the whole message. It must be blocked with "no unit 'rdd-probe'". Then, in a separate terminal, they search the harness's transcript and prompt-history files for that message. For Claude Code:

   ```bash
   grep -rlE "Can[^.]t approve: no unit .rdd-probe" ~/.claude/projects ~/.claude/history.jsonl
   ```

   Claude Code is known to save them (tested 2026-12-30, version 2.1.358), so `deny_rules.py` adds `Read` rules for those files when the hook is installed. Check that both are in the settings, and that the agent is refused when asked to read a transcript file. For another harness, if files are listed, the researcher adds the same kind of rule for those **files** to their own settings. Never deny the whole folder: it can also hold the project memory. This prevents accidents only, since a shell command can still read the files. Record what was added in `decisions/answers.md`.

## Phase 5 — Summary

Report what was done:

- files created or changed, and the branch they are on (uncommitted unless the researcher asked for a commit);
- harness(es) installed; hooks, deny rules and MCPs enabled or left off; commands detected;
- the output of the enforcement proof;
- open TODOs: undefined gates, unknown commands, smoke-test definition.

Then list **what's left for the researcher**. The agent can't or mustn't do these. Leave out what doesn't apply, and give the real names, paths and commands:

1. **Review and merge** the installation branch. Read `scripts/protected-paths.txt`, `project_checks()` in `scripts/check.sh` and the harness settings closely: they decide what passes.
2. **Review the permissions.** On Claude Code, `/permissions` lists the active rules and `/hooks` the active hooks. On Codex, trust the project and review `/hooks`.
3. **Auto mode and sandbox**, by the table "Which posture for which run" in `reference/autonomy-policy.md`. Both are set in the researcher's own settings, not in the repo. Recommend the sandbox if the project holds sensitive data.
4. **Branch rules**, if the CI workflow was installed: print the checklist from `reference/ci-and-branch-rules.md` with the real branch name. Until it is applied, a failing check doesn't block a merge.
5. **Git-host app**, only if the project wants cloud sessions or automated review and their harness needs one: the researcher installs it and chooses the repositories it can reach.
6. **Cloud environment**, if the project uses cloud, scheduled or headless sessions: the setup commands, the **names** of the variables it needs (never values) and the hosts it must reach. Say where to paste `cloud-instructions.md`, and print its "Before the first cloud run" list.
7. **What couldn't be checked**, and why: every live test above that nobody ran, and anything marked "verify" for the installed harnesses. Never leave this item out; if everything was checked, say so.
8. **A first-task prompt** to paste into a new session, normally the first card from Phase 6.

## Phase 6 — First card

Propose the first card — usually a **baseline reproduction** — and render it for review. Do not start it without approval (⛔ gate 1).

## Not during onboarding

Running experiments or launching compute; changing or regenerating data; refactoring code; inventing metrics, budgets or scheduler commands; enabling external integrations without approval; committing unless asked.
