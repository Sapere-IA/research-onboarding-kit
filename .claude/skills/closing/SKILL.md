---
name: closing
description: Close a maintenance session on the research-onboarding-kit repository itself. Tick todolist.md and bugs.md, run the kit's CI checks locally, update MAINTAINING.md (Resume here, session log, decisions), then commit and push so a fresh session can continue from the files alone. Use when the maintainer is about to stop, switch tasks, compact, or hand the work over. This is not the shipped skills/closing/, which is for research projects.
argument-hint: "[optional focus; 'no push' or 'no commit' to stop earlier]"
---

# Closing a kit-maintenance session

This repository is the kit, not a research project. The `experiments/`, `notebook/`, `configs/`, `launchers/`, `results/` and `data/` folders are shipped examples. Do not audit them as research records. Change them only if the session changed them on purpose.

**Invoking this skill is the maintainer's approval** to update `MAINTAINING.md`, tick `todolist.md` and `bugs.md`, regenerate `manifest.md`, re-render the examples if needed, commit the session's work and push it. Don't ask again. The maintainer can narrow this in the invocation (`no push`, `no commit`). It is not approval to cut a release (bump `VERSION`), tag, force-push, rewrite history or change `AGENTS.md` rules.

## 1. Find out what the session did

- `git status`, `git diff --stat`, and the commits since the last session-log date in `MAINTAINING.md`.
- Read `todolist.md` and `bugs.md` if they exist (they're gitignored).
- Separate the session's changes from any unrelated changes that were already there. List the unrelated ones, and leave them unstaged.

## 2. Tick the task lists

- Tick an item in `todolist.md` or `bugs.md` only when the diff shows it done. A half-done item stays open, with a short note of what remains.
- Add any new task or bug the session uncovered.

## 3. Run the kit's checks (the same as `.github/workflows/ci.yml`)

Run each check and record pass or fail. Fix what the session broke. If something can't be fixed now, write it in the handoff and report "not safe to close".

1. If files were added, renamed or deleted: `git add` them, then run `bash scripts/update-manifest.sh`.
2. If the renderer, the render assets or an example document changed: `sh scripts/render.sh experiments notebook experiments/*/`. Keep `render.sh` and `render.ps1` in sync.
3. If hook scripts changed: the hook adapter block must be byte-identical in every hook. Run the CI step "Hook adapter block is identical in every hook".
4. Run the CI consistency steps:
   - placeholder tokens only in allowlisted paths;
   - no stale v1 references;
   - harness-neutral wording in installable content.
5. `python3 scripts/validate_registry.py` and `python3 -m py_compile scripts/*.py`.
6. `shellcheck`, on the files CI checks, if it is installed. Say so if it isn't.

## 4. Release bookkeeping, without releasing

- Never write work-in-progress into `CHANGELOG.md`. `rdd-update` reads every entry as a release.
- If the session's changes will need a release, list in the handoff what the next `CHANGELOG.md` entry needs: the Changes, the Migration steps, and whether it's a major, minor or patch release.
- If the maintainer bumped `VERSION` in this session, check that the release is complete:
  - a `CHANGELOG.md` entry with **Changes** and **Migration**;
  - matching steps in `skills/rdd-update/SKILL.md`;
  - an updated manifest and re-rendered examples.

## 5. Update `MAINTAINING.md`

- **Resume here:** rewrite it completely, dated:
  - the state (branch, version, what's committed or not);
  - the next step;
  - what to keep in step with the SDD kit;
  - open questions.

  It must be enough for a fresh session with empty context.
- **Session log:** add one entry at the top, dated, in 3 to 6 bullets: what was done, decided and left.
- **Maintainer decisions:** add a dated entry, with the options rejected, for each decision the session made about the kit's direction. Record only decisions the maintainer confirmed. Write anything still unconfirmed under Resume here as open.

## 6. Memory

- The project record is `MAINTAINING.md`. `AGENTS.md` holds the rules for changing the kit. Propose any `AGENTS.md` change in the report, and never make it from this skill.
- If the harness keeps its own project memory, update it only with confirmed facts that aren't already in the repo. Point to files instead of copying them. List the exact text in the report.

## 7. Commit

- Stage only the session's files. Never stage secrets, gitignored files or unrelated changes from before the session.
- The message follows the repository's convention, `<type>: <summary>` (`feat`, `fix`, `docs`, `chore`), with a body if useful, plus any attribution lines the harness requires.
- Commit on the current branch. If git refuses (a hook, protection), stop and report. Never bypass hooks.

## 8. Push and finish

- Push the current branch to its upstream. Never force-push. If the push is rejected, stop: don't pull, merge or rebase on your own, and report why.
- Check `git status` and the ahead/behind count afterwards.
- End the report with exactly one of these lines:
  - `✓ Safe to close the session.` (checks pass, `MAINTAINING.md` is current, the work is committed and pushed, the tree is clean apart from listed exclusions);
  - `✗ Not safe to close yet: <reason>`.
