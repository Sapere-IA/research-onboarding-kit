# CI, CODEOWNERS and branch rules

CI is the only enforced layer that reaches every session (`hooks/hooks-policy.md`, "Where hooks reach"). But a failing check blocks nothing by itself: **the merge is blocked only when a branch rule requires the check.** The kit writes the workflow and CODEOWNERS. The researcher applies the branch rules; the agent never changes settings on the git host.

## What the installer writes

1. **`.github/workflows/rdd-check.yml`** from `templates/ci/rdd-check.yml.template`. Fill the default branch, the Python version and the install commands (`true` if there are none). It runs `scripts/check.sh all`, so `project_checks()` in `scripts/check.sh` must be filled first; until then the job fails with exit 3.
2. **`.github/CODEOWNERS`**: `python scripts/codeowners.py --owner @user --write`. Ask the researcher for the owner; never guess an account name. The block stays at the end of the file.

Check the action versions in the workflow against their current releases. If the project already has CI, keep it and add this workflow beside it.

## Checklist for the researcher (GitHub)

Print this at the end of the installation, with the real branch name. Settings → Rules → Rulesets, or Branches → branch protection, on the default branch:

- [ ] Require a pull request before merging.
- [ ] Require the status check `rdd-check`, with **GitHub Actions** as its source, so nothing else can report it as passed. It is listed after its first run.
- [ ] Require the branch to be up to date before merging.
- [ ] Require review from code owners. Skip this only if you work alone and merging doesn't deploy: GitHub doesn't let you approve your own PR, and an agent using your account opens PRs as you. In that case, read every change to a protected path yourself before merging.
- [ ] Dismiss stale approvals when new commits are pushed.
- [ ] Require conversations to be resolved.
- [ ] Block force pushes and deletion.
- [ ] Apply all of it to administrators too (no bypass list): the agent pushes as you.
- [ ] Keep deploy keys in an environment that only the default branch can use, never in repository secrets the check can read.
- [ ] Test it: open a PR with a check that fails on purpose, and confirm it can't be merged.

On some GitHub plans, private repositories don't have these rules. If they are missing, CI still reports failures, but nothing stops a merge: say so in `decisions/answers.md`.

## Other git hosts

Run the same command, `bash scripts/check.sh all --base origin/<target-branch>`, on every merge request with full history, and require it to pass. Outside GitHub Actions the base must be passed explicitly (or as `RDD_CHECK_BASE`), and so must the source branch name if commits have no `Unit:` trailer, because CI often checks out a detached commit. Set `GITHUB_HEAD_REF` to that name. The CODEOWNERS syntax and location can differ: verify.
