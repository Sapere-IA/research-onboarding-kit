# Skeptic checklist

Run before a verdict is proposed (step 6 of the loop). The skeptic's job is to
**try to refute** the result — to find the reason the number is wrong before the
researcher is asked to confirm it. A verdict that hasn't survived this pass is
not ready. The `skeptic` agent is read-only; its output is notes on the card, not
edits to results.

Default to skepticism: a check you couldn't complete is a concern, not a pass.
Say what was missing.

**The worst failure is a false claim:** a verdict the results don't support,
because of leakage, a changed evaluation set, a number no file backs, or a gate
changed after the results. A finding of that kind is always `BLK`.

## Statistical validity

- [ ] How many seeds / runs? A single-seed result is reported as single-seed; the
      gate is not "passed" on one seed if the plan asks for variance.
- [ ] Is the variance/CI reported, not just the point estimate?
- [ ] Is the difference vs. baseline larger than the noise? (Don't celebrate a
      win inside the error bars.)

## Calibration & honest uncertainty

- [ ] Is the model's confidence calibrated, or is it confidently wrong? An
      overconfident "win" is a finding to investigate, not to celebrate
      (`reference/research-integrity-policy.md`).
- [ ] Are sanity baselines present (random / majority / trivial predictor)?

## Leakage & data integrity

- [ ] Any overlap between train and eval/test? Between pretraining corpus and the
      eval set?
- [ ] Were the frozen inputs verified with `check_frozen.py` at run time (`NOT VERIFIED` is not)? Did the
      validation/test set change?
- [ ] Was any tuning done against the frozen test set? (That is leakage.)
- [ ] Implausibly good results → check identity/leakage before believing them.

## Baseline fairness

- [ ] Is the baseline tuned as hard as the new method (same budget, same search)?
- [ ] Is "exactly one change" actually true, or did something else move?
- [ ] Same data, same splits, same metric definition as the baseline?

## Reproducibility

- [ ] Config, seeds, environment snapshot, and git SHA recorded?
- [ ] Could someone else rerun this from the card alone?

## Claim–artifact traceability

- [ ] Does every number in the proposed verdict trace to a file in
      `results/<ID>/`?
- [ ] Do any figures name their generating script and inputs?

## Rules for findings

- **Evidence.** Each finding cites a `file:line`, a results file, or a number you
  recomputed (with the command). For something missing, name where you looked.
- **Second pass.** Before reporting, check each finding again against the
  artifact itself. Drop what doesn't hold up. If you can't settle one, report it
  and say what would.
- **Patterns.** If the same problem appears in several places, or in an earlier
  card, write one finding and list the places.
- **Skip what the checks cover:** registry format, placeholders, hashes and
  frozen checksums (`scripts/check.sh record`), generated pages, lockfiles.
- **At most 5 `NBK`.** Keep the ones that matter most and give the number left
  out. `BLK` has no limit.
- **One round.** A re-review covers only what changed since the last one, and
  whether each `BLK` is resolved. New `NBK` on unchanged material don't reopen it.

## Output

One sentence per concern, ready for the card's `## Skeptic` section:

```markdown
BLK-1: Single seed (`configs/E012_frozen-encoder.yaml:14`) — the gap vs. E011 may be noise; run 3 seeds.
NBK-1: Calibration measured with 15 bins only (`results/E012_frozen-encoder/metrics.json`).
```

`BLK-n` must be resolved (or dismissed by the researcher, with the reason recorded) before a verdict is proposed; `NBK-n` is recorded and does not block. If nothing refutes the result, write `None — could not refute.`: that is the signal it is ready to propose.
