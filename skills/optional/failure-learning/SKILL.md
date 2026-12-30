---
name: failure-learning
description: Turn a real research mistake (wrong prior, leaked split, unseeded run, metric shopping) into a reusable lesson, or review the last weeks' skeptic findings and reverts for repeats and turn them into checks. Drafts and proposes; never writes memory or adds a check without approval.
---

# Failure learning

## Purpose

Convert meaningful mistakes into durable, reusable lessons so the project (and
future sessions) don't repeat them. Implements `reference/memory-policy.md` for
research errors.

## Research failure examples this catches

- A **leaked split** (train/eval overlap; tuning on the frozen test set).
- An **unseeded run** that can't be reproduced.
- **Metric shopping** (gate criteria changed after seeing results).
- A **wrong prior** or unfair baseline that invalidated a comparison.
- A **silently mutated** eval set discovered late.

## When to use

- After a mistake that cost real time or invalidated a result.
- When the same error has recurred.
- When the skeptic surfaces a systemic issue worth remembering.
- Every few weeks, or when a phase of `PLAN.md` closes: the periodic review below.

## When not to use

- Trivial slips with no future lesson; unconfirmed speculation; anything with
  secrets or sensitive data.

## Procedure

1. Draft an entry from `entry-template.md` (copied from
   `templates/memory/failure-learning-entry.md`): title, date, scope, trigger,
   what went wrong, root cause, rule to remember, where to apply / not apply,
   source card/experiment.
2. **Show the exact text and ask where it should live:**
   ```
   1. Yes, global memory.
   2. Yes, project memory only (decision log).
   3. No, keep it only in the card / notebook.
   4. Revise the wording first.
   ```
3. Write only where the researcher chose. Global memory only on explicit choice,
   and only if genuinely project-independent.
4. If load-bearing, also propose an `AGENTS.md` hard rule.

## Periodic review: turn repeats into checks

A lesson has to be remembered; a check doesn't. Run this when the researcher
asks for it, or suggest it when a phase closes.

1. **Collect** since the last review: `BLK`/`NBK` lines in the cards' Skeptic
   sections, failed or abandoned experiments, reverted commits
   (`git log --grep='^Revert' --since=<date>`), and failure entries.
2. **Group by cause** and keep what happened at least twice, or once if it
   invalidated a result. Cite the cards or commits for each group.
3. **Propose the strongest fix that works**, in this order:
   1. a test, or an assertion in the code that made the mistake possible;
   2. a lint rule or a line in `project_checks()` (`scripts/check.sh`);
   3. one line in `skeptic-checklist.md`, only if no tool can catch it.
4. **Show the list and stop.** The researcher picks. `scripts/check.sh` and
   `skeptic-checklist.md` are protected: give the exact text, and the researcher
   makes the edit. Tests and code go through the usual path
   (`classification-policy.md`).
5. For each new check, show that it fails on the original mistake and passes now.
   A replaced checklist line is proposed for removal.
6. Record the review date, and what was adopted or declined, in the decision log.

If nothing repeats, say so and propose nothing.

## Output artifact

A failure-learning entry in the chosen location (decision log preferred), or
nothing if the researcher declines. For the periodic review, the list of proposed
checks with their evidence.

## Safety constraints

- **Never write global memory without explicit approval of the exact text.**
- Never store secrets or sensitive/embargoed data in any memory layer.
- The advisory hook may *suggest* running this skill; it never writes memory.
