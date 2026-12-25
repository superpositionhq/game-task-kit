# Review gameplay on the maker’s PC

Use this during [Stage 5](../SKILL.md#stage-5-test-it-on-models-then-judge-if-it-is-fair).
The agent runs the commands. The maker reviews gameplay and decides which changes are right.
A complete review ends with a local ZIP for Stage 6.

## Prepare the game

1. Finish the kit’s first look, first review and initial checker proofs. Keep the original
   project and untouched starter. Save the editable reference in `package/solution/project`.
   For T3 reproduce the defect and record what already works. For whole games keep the
   starter buildable and supply only the agreed inputs. Keep all grading details out of the brief.
2. Pick a player action and a visible consequence. For example, film the crate resting
   on its pallet, the player moving the pallet, the loss of contact, the fall and the reset.
   Confirm that the real window play records the lead-in and aftermath. Also test leaving
   the support in place. Allow a different approach or a slide before the fall.
3. Use the Windows release on a trusted PC. Keep the kit, source, task and review folder
   separate. Make sure the account running native code cannot access unrelated files or secrets.
   Follow the kit's clean login, workspace and [run audit](../run-audit.md) instructions.
   Finish or preserve any existing work in `C:\workspace` before starting. The tool creates
   that folder exclusively and preserves each job in a separate folder on the same drive.
4. For these commands use Python 3.12+ and uv. Ask before installing missing tools.
   Run from the extracted `task-from-game` directory. Use a new, short path outside the kit
   and task for each review. Never commit or submit this folder.

```powershell
$r = 'C:\reviews\cargo01'
uv run review/pipeline.py $r setup
```

## Fill in one file

Edit the generated `campaign.json` before running anything. The cargo example is illustrative.
Use absolute paths, with forward slashes in JSON. The kit and Python paths are filled in for you.

| Field | What to supply |
|---|---|
| `task`, `task_id`, `mode` | Folder containing `package`, the exact ID in task.toml and T1, T2 or T3. |
| `game`, `starter`, `extra_private_roots` | Original game folder, untouched project folder containing UEGame.uproject and any additional private copies for the kit’s audit. |
| `campaign_id`, `reviewer` | Unique letters and digits for this series and a stable reviewer alias. |
| `scenes` | Replace each key with a video path relative to `artifacts/plays`. Give each clip a unique ID, published outcome, starting conditions, valid variations, failure examples, control and regression. Use MP4 or WebM. |
| `controls` | Provide independent project folders with expected score comparisons. Include a valid alternative made from the brief alone and a known defect. Replace the example shortcut projects with suitable controls for the task. Use at least five projects. |
| `solvers` | Exact model IDs, full CLI version strings and total attempts including saved returns. Use the version after the first word in `run.json` → `run_in`. Each saved name is a folder under the task’s `runs`. |
| `cycles`, `fresh_check` | Number of proposed revisions to try. Leave the fresh check off unless a new run per solver is explicitly requested and permitted. |
| `initial_auto_qa` | Leave false for human-only first review. Enabling it adds independent critiques of the reference and returns after the human notes are locked. |

The default reuses `runs/astra`. The tool checks its input stamp, model, version and
handback. An incompatible return needs investigation. It never silently buys a replacement.
For an approved four-pass comparison, set `attempts` to 4 on each requested solver.
With two solvers and one matching saved return, the preview should show seven new runs
and one reuse. List every other matching return in `saved_runs` as well. Use an empty
list for a solver with no saved returns. Local Claude is optional. Respect Stage 5’s
conditions for starting it. Never request more trials to get a different score.

## Record and review

```powershell
uv run review/pipeline.py $r discover
uv run review/pipeline.py $r discover --approve <digest>
uv run review/pipeline.py $r desk
```

For **discover, refine, matrix and export**, the first command without `--approve`
previews the stage. Explain what will run, which services receive data and any new model
calls. Get permission for the displayed work. Replace `<digest>` with that preview's
digest for the second command. Do not type the angle brackets. Review model calls can
use paid accounts. Use the same preview procedure for each stage below.

Discovery checks saved runs first, runs the remaining attempts sequentially and uses the
original checker to record the reference, returns and T3 starter. Keep the desktop available.
Review each trajectory, handback and audit. Resolve material concerns before relying on it.
Use the printed loopback URL on this PC. Keep that link local.

- Watch the randomized clips at normal speed and compare the same action side by side.
- Pause at the event and save separate notes for what worked, what failed, the expected
  result and why it matters. Record missing evidence or abstain when the player never
  reached the situation. Do not turn a missing opportunity into a gameplay failure.
- Cover every candidate clip. Revise notes in **My reviews**. Close the desk with Ctrl+C.
  Run `uv run review/pipeline.py $r lock` once the notes are final. Then use
  `uv run review/pipeline.py $r scores` for read-only playback and grades.

## Improve the reference and checks

Before **refine**, install approved FFmpeg and ffprobe on PATH and verify the Codex CLI
login. Set `HARBOR_AUTHOR_MODEL`, `HARBOR_GPT` and `HARBOR_GEMINI` to available model IDs.
Supply `OPENAI_API_KEY` and `GEMINI_API_KEY` only in the refinement environment. Never put
credentials in a JSON file, project, log or prompt. Discovery and the desk need no reviewer keys.

Confirm permission to share the exact project, code, clips and notes with the relevant
providers. Remove personal and unrelated information before capture and review.
Codex works on a copy of the reference, checker and rubric with the consolidated feedback.
GPT gets ordered JPEGs without sound. Gemini gets the video including any audio.
The reviewers also receive the brief and scenario, and on each proposed revision the
checker, rubric and relevant notes. Both use temporary binary uploads. Deletion is
requested after use. Verify any cleanup warning. Videos over 2 GB use a temporary local
review copy or timed parts. Check events at part boundaries against the original.

1. **refine** — Run `uv run review/pipeline.py $r refine`, then repeat with the approved
   digest. Compare each proposed fix with the original observation and counterexample.
   Group repeated issues, retain disagreements and check for regressions across all runs.
   Keep new preferences separate from scored requirements. Treat AI feedback as advice.
   Check continuous motion on the original footage. The original checker captures the new
   build. Inspect the proposed code and play the result before running the changed checker.
2. **matrix** — Preview and approve `uv run review/pipeline.py $r matrix`. Read
   `jobs/matrix/done.json`. Compare each return under both checkers, then compare the
   reference and revised game under the same checker. Check the second full reference
   score, zero starter and no-action scores, partial credit and each independent control.
   Trace each award to the actual event. Test a shortcut with the same final state.
   Reopen **scores** to see both grades. Follow [calibration](../calibration.md) for
   mismatches. A high reference score alone cannot establish fairness.
3. **export** — Finish the checks in [Stage 6](../SKILL.md#stage-6-pack-it). Preview
   and approve `uv run review/pipeline.py $r export`. This runs any requested fresh
   checks and the kit exporter. Verify the printed ZIP against the intended game,
   instructions, licensing and evidence. Follow [the kit’s submission instructions](../lab-export.md).
   Only the selected task archive belongs in the handoff. The review tool never uploads it.

## Resume safely

Keep the configuration and inputs unchanged. Repeat a completed stage to reuse its receipts.
Create an empty `STOP` file in the review folder to pause before the next job. This leaves
the current process running. If a job was interrupted, inspect its reservation, output,
provider activity and workspace record before deciding how to recover. Keep failed attempts.
Never delete a reservation just to retry. For changed inputs, preserve the folder and start
a new review using only compatible saved returns.
