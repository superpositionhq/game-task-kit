# Use the first playtest to check the verifier

This is part of the existing workflow. The agent maintains these private notes for the maker. Reuse
existing recordings, audit and feedback. No extra reviewer, model run or questionnaire is required.
Keep the notes out of the package and solver workspace. The helper never executes game code or awards points.

## First playtest

In the task folder, create a private `calibration.md` before writing checks. Leave this guide in the skill
directory unchanged. Use a heading and one line per material
observation. Four fields separated by pipes. The example below illustrates the format.

```md
# First playtest
- F01 | The hit feels weightless | defect | D4. Compare transfer of weight and blade follow-through at contact. Maker clip 00:21.
- F02 | Recovery worked | acceptable | D5. Expect health to rise after use. Maker clip 00:36.
- F03 | Could not tell which unit was selected | unclear | D2. Look for a readable marker during a target switch. Clip 00:52.
- F04 | Prefers a blue sky | outside | No sky colour specified. Personal preference, no penalty.
```

Use unique IDs and preserve the maker's words or a pointer to them. Keep positive, negative, mixed and
withdrawn observations. Split distinct claims. Record withdrawals as outside, with the reason. Never infer a
failure from silence or from one unsuccessful attempt. If feedback is sparse, record what the maker did say,
including an unclear observation tied to the central outcome where necessary. For a later model, use these
same examples to test the requirement, without assuming it shares the first model's defects.

## Stage 3 comparison

After the first-review handoff, append a block to the same private notes. Use unique C-number IDs for
the author's findings, separate from the original feedback. Cover all requested systems, grouping
equivalent evidence. Cite both implementations and predict an observable outcome on each before grading.
Use the existing decision field for the attempt against the brief. Use unclear when unverified. Record
which findings go beyond maker feedback. Include positives, ties and shared faults. For example

```md
# Comparison
- C01 | D4 shield response F01 | unclear | Reference=guard handler holds through contact. Attempt=defense cancels early. Expect=compare held block against an incoming hit before and after contact. Replay needed.
- C02 | D8 retry, independently discovered | acceptable | Reference=reset function restores health. Attempt=reload recreates player. Expect=both start fresh despite different implementations. See retry clips.
```

Use Reference=, Attempt= and Expect= in this order. Include source or clip locations and distinguish
prediction from observation. Link the C IDs through the existing review just like F IDs. The helper
checks record structure only. During proof verify coverage and both predictions against the evidence.
If revisiting an older task keep the old notes and scores intact in the original revision.

Predict observable differences against the approved game and, for maintenance, the unchanged start.
Compare equivalent situations. Judge only what the public task actually promises. Include visible defects
of any size in normal play, including those found beyond the maker's feedback. Distinguish actual defects
from preferences, capture errors and unchanged inherited faults outside the task. A missing
obligation in the brief is a task design issue. Never invent a hidden requirement or use a comment as a
numerical pass mark. A deliberate hands-on boundary comparison is a decision, distinct from an
informal comment. Keep the original record and log corrections in locks.md.

## Maker decision controls

At intake and after each comparison, inventory the original conversation, later playtests, ladder
artifacts, prior checks and revision notes. Separate the maker's accepted and rejected examples from
reviewer estimates, preferences and withdrawals. Preserve alternative interpretations of borderline
answers. A fresh grader starts with these decisions even if the old code, weights and scores are set
aside. Compare the IDs to the preceding inventory at handoff. Keep the original with its source records.
Only a specific superseding decision can retire a comparison. Cite it and the retired ID in locks.md.
Record observations without a paired boundary in the ordinary feedback rows above.

If there are no paired decisions, put `# Maker decisions none` on its own line in the private
calibration.md after checking the sources. Otherwise list the stable IDs in lexical order on that line,
for example `# Maker decisions L01 L02`. Keep one ID per boundary, including separate low and high
ends. Copy the private maker-decisions.json forward independently of rubric numbering. Example entry
for one boundary (declare just L01 for this example)

```json
{
  "L01": {
    "source": "Playtest 2, clips B2 and B3, maker called B3 too easy",
    "requirement": "D4 reward a well-timed catch",
    "context": "Same approach, measured from input to the last successful catch",
    "units": "seconds",
    "accepted": "B2",
    "rejected": "B3",
    "accepted_value": 0.2,
    "rejected_value": 0.4,
    "pass_mark": 0.3
  }
}
```

Use observed values in the check's units. Check timing origin, pauses, sample resolution and ambiguity.
Repeat a finer measurement if both settings appear identical. Never infer a cutoff from a model score.
Use the same rule for every implementation. Verify legitimate alternatives and the reference separately.

Before Stage 4 sign-off, get the digest with `python calibration.py --task <task folder> --control-fingerprint`.
Run the real scoring function on matched variants with other conditions held fixed. Reuse valid captured
evidence. Save the resulting item rows from the private harness under the task folder outside package.
Each row is a separate JSON file with the actual `id`, `level` and `why` plus `decision` (L01),
`variant` (B2 or B3 here) and the run's `fingerprint`. Write maker-controls.json alongside the inventory.
For example

```json
{
  "fingerprint": "<digest from this run>",
  "controls": {
    "L01": {
      "item": "R12",
      "check": "catch.py score_catch",
      "evidence": "catch-test.py, recordings B2 and B3",
      "units": "seconds",
      "pass_mark": 0.3,
      "accepted": "controls/L01-B2.json",
      "rejected": "controls/L01-B3.json"
    }
  }
}
```

Put the original numeric pass mark directly in the scoring condition. Read the active value and
units from that checker into the control report. Convert measurements into the calibrated units.
Do not replace the tolerance with a related behavioral test. For a qualitative comparison with no
numerical boundary, use `"units": "qualitative"` and omit all three numerical fields.
The accepted variant must earn more item credit than the adjacent rejected variant. If another failure masks the difference, isolate the property. Preserve partial credit for
independent successes. A missing observation stays open. Do not add a second reward for one behavior.

The normal calibration command checks the inventory, agreement with recorded tolerances, control records,
item IDs, levels and freshness. Review the original history, test harness and cited footage independently.
A digest cannot prove the inventory is complete or that the harness ran the claimed code. Rerun the
paired checks on revision. Keep this private check out of the solver and submitted grader.

## Stages 3 and 4

Use the existing checks.md rows. Link observation IDs to rubric IDs, evidence locations, control predictions
and why the measurement distinguishes the requested outcome from a plausible imitation. Record what the
evidence cannot establish. If the evidence is insufficient, first inspect retained clips, then add a targeted
play if needed. Calibrate genuinely unresolved subjective boundaries using checker.md.
For each confirmed visual defect, identify the single scoring consequence and a clean control.
If both get the same credit, or one fault changes several awards, keep the finding open until corrected.

In the existing audit.md record **all** findings, each on one line in the same four-field format.
Use headings for provenance. Do not put pipes inside the first three fields.

```md
# Audit
- A01 | R03 can pay for a status-only hit | fixed | Paired miss and contact now differ. See controls/hit and log 17.
- A02 | R08 ignores colour | immaterial | D7 permits any colour. Both options leave the selected player readable in clips 2 and 4.
- A03 | R09 credits motion without contact | open | Need a view of the hand and handle.
```

A claim is material if it could change credit for a published requirement or hide a regression, even when
the total stays on the same side of the eligibility cutoff. Demonstrate each fix and justify every dismissal.
A partially fixed material finding stays open. Do not close the lock on a known measurement gap.

Run from the skill directory with the task folder in `$task`. Use the kit's bundled Python if needed.
Before closing Stage 4, run the helper and verify the source excerpts and cited evidence by inspection.
The helper checks the two records and the rubric here. Item-level reconciliation follows once a score exists.

```powershell
python review_rubric.py --task $task
python calibration.py --task $task
```

## Stage 5 and final package check

Before looking at the cutoff, compare the formal score with the actual evidence. Save one review per
run outside package. Use the full score.json or the current full rescore file after checking grade.py
--status. A quick result cannot sign off a task.

```powershell
$score = Join-Path $task 'runs/astra/artifacts/score.json'
$review = Join-Path $task 'runs/astra/calibration-1.json'
python calibration.py --task $task --score $score --review $review --draft
# Fill in feedback, verdict and evidence for every item, then run without --draft.
python calibration.py --task $task --score $score --review $review
```

Draft creation never overwrites an existing file. It reports open work (exit 1). Use a fresh name after
changes and carry forward only evidence you have rechecked. Exit 2 means invalid or stale inputs.
Exit 0 confirms structure and coverage only. Verify the substance of the cited evidence in all cases.

- **feedback** lists relevant IDs, e.g. ["F01","F03"]. Link each material observation to all affected
  items. Leave the list empty where the maker gave no feedback. Write one evidence line there too.
- **verdict** starts open. Use supported when the saved evidence establishes the exact award or loss.
  Use resolved for an investigated discrepancy only after explaining why the decision is now correct.
  Keep overcredit, undercredit, unreached or uncertain open until resolved. A deduction needs an observed
  fault. Check each awarded level, each withheld level and each decision not to deduct.
- **evidence** cites the relevant recording, timestamp, control or trace and what it proves. Give reasons
  for differences from the maker's observation. A matching score is insufficient. Say which part of a
  public requirement a successful action demonstrates. Score independent outcomes under separate IDs.
  If a locked item bundles them, document the issue and prototype a separate revision. Do not
  silently reinterpret the existing score.

When a check misses a legitimate implementation, identify the first divergence. Distinguish a failed
action from a route that never reached it. For unobserved features describe another correct implementation
and verify that the check accepts it. For unwarranted credit, reproduce the defective case and find the
weak observation. For ambiguous text revisit lock 2. For infrastructure failure rerun only invalid work.
For a genuine failure retain the result. Do not change the weighting after Stage 4.

Batch corrections across affected builds, including the starter, reference and relevant negative controls.
Use --rescore for measurement-only changes, --update for changed plays and clean validation when required.
Repeat the affected controls and fresh critical plays. Refresh the review against final evidence before
eligibility and again at packaging. Keep the existing --same-as and --status checks. The helper checks
review freshness against local documents, grader source, rubric and result. It cannot authenticate recordings,
verify a citation, prove completeness of transcription or replace the full package comparison.

## Existing locked tasks

Work on an isolated copy. Transcribe prior observations and audit findings with source pointers and label
them retrospective. Preserve originals and all locks. Do not install a new adapter into a locked game.
Use the existing grader and evidence. Add --diagnostic to both review commands for preliminary item lists
or legacy results without a matching score mark. Diagnostic reviews always withhold sign-off. Do not compare
a new private draft as if it had already passed clean validation. If the solver inputs still stand, correct
and regrade the saved attempt. If the public requirements or start must materially change, reopen the
appropriate lock and obtain a fresh attempt.
