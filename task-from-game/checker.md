# The checker: stages 3 and 4

## Stage 3: lock what is played and saved

**Start with the two games.** Read the locked brief including the design document, first-look trajectory,
maker feedback and the two frozen projects. Keep the maker's observations intact. Before choosing plays
or opening a previous rubric, work across the whole brief by system. Include systems nobody mentioned.
For a change task compare both against the start and protect unchanged behavior. If a project is missing,
record the gap and restrict conclusions to available evidence.

Trace each promised action from input through rules to the rendered or audible result on each side.
Match equivalents by purpose across different architectures. Separate starter and supplied assets from
authored changes. Inspect relevant code, configuration, authoring scripts and asset use. For opaque assets
use safe inspection or recorded behavior. Never execute untrusted authoring scripts or infer quality from
file counts, names, asset hashes, implementation complexity or resemblance to the reference. Treat
trajectory claims as leads. Look for successful alternatives, a better attempt, shared failures and
reference defects as carefully as missing behaviors.

Append the comparison to the existing private calibration notes as described in [calibration.md](calibration.md).
Predict the observable result for **each** build before scoring. Distinguish observations from hypotheses.
Use matched recordings to check the meaningful differences. Select short new plays only for unanswered
questions. Align by event, camera opportunity and starting conditions, allowing different timing and routes.
If the source differs but players get equivalent results, preserve equal credit. If the reference misses
a requirement, raise the issue and keep the requirement intact. Resolve material unknowns before lock.

### Keep local probes in the background

Follow [local jobs](local-jobs.md) for batch runs. Reuse one clean snapshot per build configuration. Collect
many event frames and measurements from one play. Prefer sparse event captures for individual moments and
continuous clips when the motion between frames matters. Use the shared `probes.py` functions from
`checks.py` where appropriate. Record missing data separately from a failed gameplay requirement.

Start with a timed `-nullrhi` replay for mechanics. When you need to see the result, use
`tests/grader/offscreen_probe.py` with the package's Python and FFmpeg. Use it for visual exploration,
calibration, diagnostic replays and ladder clips. It needs no cloud service. It launches one packaged
game at a time with DX12, a private user directory and a fixed simulation step. It reads the engine's
frames directly. It never drives the keyboard or mouse or records the desktop.

From the package root, substitute the actual paths, seed, clock rate and duration. Use a new output folder
outside the package on each attempt. Pass gameplay switches as repeated `--option Name=Value` or `--option Play`.

```powershell
.\tests\python\python.exe .\tests\grader\offscreen_probe.py --exe "$binary" --inputs "$replay" --out "$freshFolder" --seed 714 --duration 4 --fps 60
```

- Use a packaged development binary under Binaries/Win64, a replay file and a status stream with simulation
  seconds in `time`. Match the game's actual replay rate. First run a short moving sample. Check the clip
  for real movement, visible HUD and intended camera. Check the log for the intended GPU. Compare input
  timing, state and visible consequences with the same seed and actions from a retained real play.
  A successful encode alone proves none of these. Document gaps including missing Slate UI or audio.
- Keep probes short. PNG readback is expensive. Allow about 4 MB per frame plus 1 GB free. The tool
  verifies the frame count, dimensions, final time and decoded clip length before removing raw frames.
  Use `--keep-frames` for pixel inspection. Clips have one padding row. Do not measure live performance from
  a fixed-step replay. Avoid competing GPU loads during timing-sensitive work.
- On failure or missing evidence, try a different off-screen probe when it could resolve the issue.
  Queue only comparisons that genuinely need the desktop. Preserve mandatory real input, screen
  coverage, full rounds and model video.
  Never count a probe as a scored window play, a test of physical controls or proof from an independent capture.

### Before unattended desktop tests

**The menu preflight gates unattended window plays only.** Apply this rule before the first preflight
and whenever a slot is unavailable, interrupted or over. Leave focus, mouse and keyboard alone outside
an agreed slot. A request for time is not permission. Never infer permission from silence or inactivity.

1. List the specific plays that require real input or desktop capture in the existing private
   `checks.md`, with the missing evidence and executable path. Separate mixed jobs so background
   work can run without launching any window plays.
2. **Immediately run the next independent task.** Check open outcomes across the entire brief.
   Run headless or off-screen probes, implement measurements on saved frames, test failures and
   valid alternatives, or prepare and check the pending input scripts without sending input.
   For example, a pending menu click still leaves a recorded roll available for a rotation test.
   Keep measurements provisional until their required evidence is complete.
3. Inspect worker results and failures after each batch. Continue with newly available work. Monitor
   active jobs through completion if they can unlock more work. A queued job, an outstanding request
   or an empty worker queue alone is insufficient reason to end the turn.
4. If only desktop-dependent work remains, explain what was completed, which remaining outcomes
   need the desktop and why each cannot advance in the background. Request one slot for the remaining
   batch, distinguishing the preflight from subsequent plays. Use measured durations and flag unknowns.
   If the maker has already deferred access, respect that decision and leave the batch ready.

Use the package's guarded `grade.py` and `window_play.py`. The underlying input library alone lacks
the guard. Follow these steps for local recording batches, including custom runners and resumed sessions.

On Windows, `grade.py` runs a fail-fast non-black desktop frame preflight (`desktop_guard.preflight_desktop_capture`)
before building or playing whenever windowed plays are scheduled. A missing display adapter or non-interactive desktop
session fails in seconds with exit code 2 and `desktop-preflight.json` diagnostics instead of hours of black recordings.

1. **Stage each build once.** Keep separate fixed launch folders for the reference, submission
   and any other build that needs desktop input. Record the resolved launcher and actual game
   executable paths, verified package manifest and build identity in the private run notes.
   Put timestamps and job IDs in evidence paths only. For example, keep
   `build/ref/Windows/UEGame.exe` in place and write to `sessions/<attempt>/ref/plays/`.
   A cache hit copied into a new job folder still creates a new executable path.
2. **Preflight each build while the maker is available.** During the agreed slot, run the shortest
   real menu play on the reference and on the submitted build from their final paths, with the
   unattended launch flags. For a game without a menu use its first observable interaction.
   Check the recording, response, clean exit and absence of blocking prompts. Record success
   separately per build. Resolve any prompt using [interruption recovery](#recover-from-an-interrupted-desktop-play)
   and repeat the affected preflight before including that build in the unattended queue.
   Unreal can still open a listener even with UDP messaging and trace server startup disabled.
3. **Resume from the verified paths.** Before each batch or retry, confirm the previous process
   has exited and recheck both paths and the package against the approved manifest. Keep completed
   evidence. Retry only interrupted or missing plays with fresh output and isolated writable state.
   Never copy the executable into a new timestamped session to retry. Never replace a running
   build or trust a folder by name. If the build or either path changes, repeat that build's
   preflight. This includes a fresh archive left in a different folder by `grade.py` when its
   preferred destination is occupied.

Keep formal clean builds and independent workspaces separate. A local preflight cannot replace
required fresh validation. Stay within the agreed time and scope, return control promptly and
tell the maker. No admin rights, firewall changes or disabling security tools.

### Test automatic pause on focus loss

Only for a public live focus requirement, schedule a separate real-input play in an authorized slot.
Use the experimental timeline action once. It attempts a genuine foreground switch to a small
verifier-owned window outside capture, monitors the exposed game and returns only from that helper.
Windows may refuse. Never force activation, use Alt+Tab, disable the guard or accept an arbitrary popup.
The usual interruption, discard and retry rules still apply. This action has no headless equivalent.

For example, after reaching active gameplay, adapt these controls and timings to the brief.

```json
[[0.0,"keydown","w"],[0.35,"shot","moving"],[0.50,"keyup","w"],
 [0.50,"focus_loss",1.5],[0.80,"shot","returned"]]
```

Release all inputs before transferring focus. Duration is 0.25–3 seconds. The timeline clock stops
during the action and continues on return. No game input is sent during the interval. Use
`a, b = play.focus_interval(1.5)` for the verified interval in window/window.webm. Check footage
before, inside and after it, with the game's status as corroboration. The receipt proves the transfer
only. Require visible automatic pause, suspended combat and movement, and correct post-return behavior
per the brief. Where required, explicitly resume and verify normal interaction without stale motion.
This released-key example cannot establish clearing a physically held key. Report that gap if required.

Pilot on both builds with an otherwise identical focused control where action continues. Reject tests
that start paused or have no observable motion or threat. A frozen capture or ordinary background
throttling cannot prove pause. Test a broken no-pause control. Require real validated captures before
locking. If the platform blocks the switch, report an infrastructure gap and continue independent work.

### Recover from an interrupted desktop play

1. The guard checks focus and capture area before recording, during waits and before input. If a notification
   covers the game or steals focus, let it clear. The grader discards the interrupted attempt, queues a fresh
   play behind the others and backs off 5 then 20 seconds. It stops desktop work after three consecutive
   interruptions or three attempts on a play. Background plays run first. Check `desktop-events.jsonl` beside
   `plays/` and the actual missing plays. Keep all completed trials. Treat an interrupted standalone pilot
   the same way, excluding partial media from every archive.
2. If the desktop stays blocked, inspect the foreground after input has stopped. Only for a confirmed Windows
   Firewall inbound access request for this exact packaged executable, verify the system dialog and full path
   against the build, then use its explicit Cancel or Don't allow control if accessible and permitted.
   Never grant access, guess from the title, automate elevation or interact with unrelated prompts.
   For an ordinary app covering the game, relaunch just the affected play once the desktop is available.
3. Keep a private list of blocked trials, build path and next steps. Continue all possible background builds,
   headless trials, evidence review, scoring work on complete results and documentation. Recheck after each
   batch. For a saved result use `grade.py --update <folder>` with the same project and `--quick` if originally
   quick. This writes a rescore. A required fresh end-to-end validation still needs a full successful run.
   Never loop on the same obstruction. If it persists and nothing else can advance, explain the precise action
   needed to resume. Do not save unrelated window contents in the evidence.

### Recover a local run

After a timeout, interruption or scoring error, keep the original artifacts and work on a private copy.
Run `grade.py --status <task folder>` from the package. Check the project digest, play marks, completion
records and actual files for the required observations. A missing score file says nothing about how many
plays finished. Never match recordings by filename alone or stamp stale evidence as current.

| What changed or failed | Least work needed |
|---|---|
| Only the reader, scoring logic or approved rubric changed | Iterate on the affected item(s) with `grade.py --rescore <folder> --only R04 R12` against saved positive and negative examples (diagnostic only; no full score). Once verified, run one full `grade.py --rescore <folder>` on each compatible set. Add `--quick` for a quick estimate. |
| A play changed, was interrupted or lacks the necessary view or trace | Identify the missing observation and verify any new timing, spacing or camera tweak with a 15–30 s isolated probe first. Then use `grade.py --update <folder>` for changed or missing plays with the exact original project. If a mark still matches but the media is unusable, isolate that play outside the working copy's `plays` folder first. |
| The game changed or evidence cannot be tied to the build | Collect fresh evidence for the affected build. Keep other builds' valid recordings. For changes to model inputs follow the main skill's dependency table. |

If scoring stops at one item, exercise the other checks independently on completed plays to find all
failures before another capture. Keep diagnostic results separate from rewards. For deferred visual judging,
test packet preparation offline. The local rescore command cannot publish Stage C requests. Use the
[visual judging procedure](visual-judging.md) for that step. A new prompt or evidence selection needs
new authenticated judgments even if the original frames suffice.

Record plays reused, plays repeated and why, remaining gaps, and time spent collecting versus scoring.
A rescore tests the scorer. It cannot demonstrate a fresh build, new runtime, repeatability across plays or
clean end-to-end execution. Preserve required clean runs, fresh judgments and release checks.

### Design the outcome before the check

During Stage 3, use the comparison in calibration.md to trace the brief in both directions. For
each material requirement, identify the outcome a player or reviewer can observe. Mark the available
evidence as direct, indirect or missing. Include the end-to-end goal, completeness and requirements
alignment across the whole task. For a change, distinguish new behavior from protected behavior.
Use checks.md for the working map. Keep examples unweighted until the probes work.

1. Ask which parts could fail independently while the others still deliver value. Give those outcomes
   separate consideration. Keep multiple camera angles, state changes, controls and repeated trials
   under one outcome when they corroborate the same claim. One play can support multiple claims.
   Trace one injected failure through the map to catch duplicate deductions and cascading losses.
2. Separate the setup from the evidence and the score. Record the opportunity to act, observations
   that decide credit, and independent corroboration. A captured valid input that gets no response
   can demonstrate failure. An absent input trace or unusable view leaves the claim unresolved.
   Test both cases. Plan a second way to reach a later outcome if an earlier action can fail.
3. Predeclare the rule across routes. One success can establish that something is possible. A claim
   about consistency needs representative trials and an explicit rule for conflicting results.
   For comparisons, hold the starting state and observation time constant. Check whether the effect
   exceeds ordinary variation on matched controls. Avoid rewarding a negligible difference by accident.
4. Try the closest partial success. If a retry fails but pause works, preserve the pause outcome.
   If a hit needs both a valid contact and corresponding damage, explain why either alone falls short.
   Use a deterministic gradient when measurements support five meaningful levels of one outcome.
   A count of unrelated successes is not a scale. For example, if a brief requires timed attacks to
   beat repeated clicks, test the timing window first. Compare speed, stamina and exposure from the
   same opening. A ladder could distinguish no timing effect, a link alone, and a link with one, two
   or three demonstrated benefits if those benefits are equally important. Score a separate kill
   condition only for the independently requested defeat. These examples add no game requirements.
5. For indirect or missing evidence, identify a plausible defective implementation that passes today.
   Pair it with a legitimate alternative and a minimal discriminating play. Reuse recordings first.
   Implement and run the smallest missing probe. Record unsupported claims and concrete blockers.
   Never infer a missing feature from a failed detector. Check the revised map against actual code
   for extra branches, hidden prerequisites and conflicting evidence before validating weights.

### Measure animation across rigs

When animation matters, test a short action before scheduling a full run. Use the same code on the
reference, the attempt and any applicable starter behavior. If the public interface is missing, go back
to Stage 2 before relying on extra data. Never penalize an older attempt for omitting a later requirement.

1. **Identify the parts.** Read the roles the developer supplied for the actual skeleton, meshes or drawn
   parts. Check actor and spawn identities, hierarchy, timestamps, finite transforms, attachment changes
   and event order. Keep the rules independent of local asset names. No model call is needed to map a rig.
2. **Check the binding independently.** Match the final pose to independently captured engine transforms
   where available. Project the relevant landmarks into captured frames and verify that the visible parts
   move with them. Check the camera alignment too. Use another angle when depth or occlusion matters.
   Two fields written by the game cannot confirm each other. A moving root cannot establish foot contact.
3. **Measure the outcome in code.** For sliding, track a loaded sole against the ground until it lifts.
   For a detached boot, compare the visible boot with the ankle through the step. For a weapon, follow
   the grip through a swing and allow real handoffs. A strike marker locates an opportunity. Confirm
   contact and recoil separately, including after a lethal hit. Compare with an omitted strike where useful.
4. **Challenge the check.** A different valid rig should still work. A moving hidden skeleton inside a
   stationary shell must fail the binding check. A real slip should change the motion result. Distinguish
   a missing recording, a hidden foot and a missed action from a measured defect. Reuse compatible plays
   and capture only the missing evidence during repairs. Keep separate visual judgments for qualities
   that these measurements do not establish.

### Plan the plays

Use the private [calibration record](calibration.md) from the first playtest. For each material contrast
plan a comparable moment on the reference and the attempt. Save the before, action, response and recovery.
For a feature or repair, include the unchanged start and a situation that should still work. Reuse existing
plays where they show this. Document an alternative valid approach and how to reach it if the first path fails.

Decide every play the checker makes: set situations, full matches on fixed seeds, one visit to every screen with real key
and mouse input, and one full round in a window from the menu to the end, at least 60 seconds long. Between them they
win, lose and try again.

**Save more than you need.** A new check on saved plays costs minutes; a new play costs every build again. Put what you
might want in the status file now: where the things that matter are, how fast they move, and which keys the game got.
Plays in a window also save a video, the pictures you ask for, every key with its time, and the game's log.

**Test the route before scoring the outcome.** For conditions that change across valid games, follow
[calibration.md](calibration.md). Write the game-specific strategy once per task. Prefer responding to events.
Test a valid shift in layout or timing, then a broken control, and repeat fresh plays. Record where
the driver got to separately from what the game did. A completed script proves only that it ran.

**The status file is the game's own word, so it never earns points alone.** A game could write the right rows with nothing
behind them. Back every item with something the checker saw itself: a picture, or a key it pressed and what changed
after. If a claim depends entirely on self-report, obtain independent evidence. A key press proves
an attempt. Check its consequence and an opposite case, such as a miss.

**When evidence is missing, run the next useful probe.** For each material gap describe in
`checks.md` the situation, the observable difference and what would disprove the prediction. If the
recording already shows it, implement and test a measurement on that recording. Otherwise create
and execute the smallest play that exposes it, off-screen where possible. Inspect what was captured.
If the route missed the event, repair the route. If the event was obscured, change the view or timing.
If a known failure still earns credit, challenge the measurement with a controlled change and try a
different observable. Recheck legitimate alternatives. Preserve genuine ties.

Continue while a feasible test could settle the question. When blocked, document what you tried,
the observed limitation, why alternatives cannot settle it and the smallest decision or access needed.
Continue unrelated work. Missing evidence cannot earn a pass or a zero. A material gap blocks sign-off.

- **Give each thing its own start.** Use the start options to begin a play right where the thing happens, with what it
  needs already there. Then one broken menu, launch or early step can't take down the checks that come after it. One full
  round from the menu still proves that it all works together. Record which outcomes use each play.
  Split a play if one missed event would obscure several independent outcomes.
- **Save the proof that the test happened:** the key arrived, the game was in play and not paused, and the situation came
  about: the two things met, the ball was loose, he had enough gold.
- **Use seeds the model has never seen.** None of the checker's seeds may be in the text, the project or its tests.
- **Take several pictures of any number you have to read:** at least five within a second, while it should stay the same.
- **Wait for the game, not the clock.** Start every window play with a `wait` row, and put one after each key that changes
  the screen. A fixed delay that is right on this PC is wrong on a slower one.
- **One missed button costs only its own check.** The play goes on after a wait that runs out. Where the game has a second
  way to do the same thing, use it next, so that the rest can still be scored.
- **Read a value once it has settled,** not in the moment it changes.
- End a play as soon as its result is known, but not before everything in it has been saved.
- The shared scheduler permits up to two CPU replays across kit sessions when resources allow. Check that
  parallel results match serial ones. Window plays and builds run alone. Run one formal grade at a time on
  the fixed submission paths. The worker's separate output folders are for development.
- **Probe short before committing a full play.** Before adding or editing a multi-minute play or a matched pair/trio to
  fix an opening sequence, combat reach, trigger timing or camera angle, run an isolated 15–30 second probe first (off-screen
  where possible) to confirm the exact cue fires. Never spend a full capture slot debugging an unverified opening.
- **Fit comfortably inside SP Lab's 2-hour cloud verifier budget.** SP Lab's baked Windows UE 5.8.4 runner provides
  16 CPUs, 56 GiB RAM and 300 GiB storage with a **2-hour (7,200 s) verifier timeout** (~110 minutes usable after the
  10-minute teardown reserve). `grade.py` stops 10 minutes before the budget with an error naming the last step, never a
  score. Reserve **20–30 minutes** for a cold Unreal build, packaging and final grading, and target **under 60–75 minutes
  of total play time**:
  - **Keep separate windowed launches lean (aim for 6–12, not 25+).** Each separate game launch adds ~45–65 s of fixed
    boot, warmup and teardown overhead before gameplay starts. Combine independent checks onto shared plays and run
    pixel-free checks as parallel `-nullrhi` headless plays.
  - **Start right where the check happens.** Use start options or checkpoints so targeted plays run 15–45 s and end as
    soon as the outcome settles; keep only one full 60–90 s round from the menu.
  - **Drop redundant seed repeats before dropping kinds of play.** Repeat a seed only when behavior is genuinely
    stochastic.
  Check free disk space before builds or captures: hold heavy builds/captures below 30 GiB free and hold all new work
  below 15 GiB free. Delete superseded diagnostic clips, raw PNG dumps and obsolete scratch caches once newer verified
  evidence replaces them. Write in the report how long the check took and how much disk it used.

**Lock it when:** every play has been made once on the finished version, all of them ended properly, and every line of
`checks.md` can be answered from what was saved. Confirm the evidence exposes each material distinction.
If the reference alone cannot demonstrate a contrast, name the existing clip or control that will test it.

## Stage 4: checks, pass marks, points

**Measure before allocating points.** Start with the outcomes promised in the brief and their importance
to play. Keep the first experiments unweighted. Run each proposed measurement on a valid example and
a contrasting failure. Check that a legitimate alternative keeps its credit and repeatability is adequate.
Use the Stage 3 probe guidance for any gap uncovered here. Reopen only affected plays and refresh their
evidence on each applicable build with `--update`. A change to measurement logic alone uses `--rescore`
when a grader already exists. Never discard a requirement because another one is easier to measure.

### Faults that stopped our graders

| What happened and why | Wrong | Fix |
|---|---|---|
| Zen exited and packaging produced no score. The restricted child could not open the elevated grader. | `["--owner-pid", str(os.getpid())]` | Omit the flag. Keep the child handle and call `child.terminate()` and `child.wait()` in cleanup. Give it only accessible paths and pipes. |
| The probe always looked occluded because `WindowFromPoint` skipped our STATIC window. | `CreateWindowExW(0, "STATIC", title, style, ...)` | Use `style \| SS_NOTIFY` (0x100). Retry brief coverage for a few seconds before reporting interruption. |
| Flip-model capture froze on frame one. | `GetDC(hwnd)` or `PrintWindow(hwnd, ...)` | Capture the composed screen with `GetDC(None)`, crop the visible client and verify a known scene change changes the frames. |
| A healthy game missed an attack, restart or meter and lost the whole score. | `if not hit: raise CheckerError()` | `if not hit: return 0, "no hit"`. Continue other items. Only harness faults withhold reward. |
| The game held its file open (Windows error 32) or was halfway through a row. | `json.loads(path.read_text().splitlines()[-1])` | Poll `rows_of(path, 65536)` with a short deadline. Retry sharing failures and incomplete lines. |
| A changed function failed on its first call with a string path or undefined name. | `root / "Engine"` with a string | Use `Path(root) / "Engine"`. Compile the modules and exercise changed functions with small fixtures to catch name and type errors. |
| UE died when the work folder pushed the cache path over 119 characters. | `out = deep_test_tree / task / version` | Use a short dedicated root such as `Path(r"C:\g") / run_id`. Check the full cache path stays within 119 characters. |

### Build checks as you go

As soon as a measurement distinguishes the intended cases, give the outcome a stable ID in
`checks.md` and register its working callable in the package's `checks.py`. Use that same code for
further pilots. Keep weights out of the pilot. Replace the template examples. Never substitute
a constant, a saved verdict, or a separate scoring script for the check.

- After each batch, run `grade.py --check-coverage R01 R02` with **all** implemented IDs from
  `checks.md`, independent of the registry. This checks wiring only. Exercise each registered
  check on passing and contrasting evidence and record the inputs, observed levels and reasons
  beside its ID. Follow the visual judging rules for live pilots and keep receipts.
- Track pending outcomes explicitly. If evidence or a judge is unavailable, keep that item open
  and continue other checks. Report implemented, exercised and pending IDs separately. Never
  use an incomplete comparison to reject a task or report a formal score.
- Before locking Stage 4, reconcile every outcome against the full brief and rubric, run
  `grade.py --check-rubric` and complete the clean validation below. Registration alone cannot
  prove the checks work. Resolve every missing execution or contrast before Stage 5.

Only after the pilots establish what the measurements distinguish, finalize the independent criteria,
choose scales and allocate the permitted weights by importance. Record the evidence in the existing
`checks.md`. Freeze the rubric before formal validation. Point predictions below apply to scored validation
runs. During unweighted pilots predict the observable result instead.

**Most of the checker is already written.** `tests\grader\grade.py` and `tests\grader\shared\` find Unreal, build and
package the game, run the plays, send real keys and mouse moves, know when a play has ended, save everything, apply the
score formula and tell a PC fault from a lost point. Don't rewrite them. You write
them in the package folder:

- `tests\grader\checks.py`: the plays, and one check for each item. Start from the examples in it;
- `tests\rubric.json`: the items and their points;
- `tests\grader\inputs\`: the key presses for plays without a window.

If a shared piece has a fault, fix it and say so in the report, so that everyone gets the fix.

| Command (with `tests\python\python.exe`) | What it does |
|---|---|
| `grade.py --baseline <folder>` | From the untouched start's saved plays: refuses if any item pays it a point or charges it one |
| `grade.py --check-rubric` | Checks the rubric rules and exact callable coverage before building |
| `grade.py --check-assets` | Finds assets that the start or the finished version uses but the package doesn't hold, and supplied ones missing from `supplied.md`. Run it from the package folder |
| `grade.py --same-as <folder>` | Compares this package with another copy, and names every file that differs. `evidence\` is left out |
| `grade.py --check-text` | Checks public files for private evaluation details. Run it from the package folder |
| `grade.py --quick` | The build and one play of each kind. An estimate, in `quick.json` |
| `grade.py --rescore <folder> --quick` | The same estimate from a full check's saved plays, to compare with |
| `grade.py --rescore <folder> --only ID [ID ...]` | Diagnostic re-check of only the named rubric items on saved plays; writes `partial-rescore-*.json` with no full reward |
| `grade.py --rescore <folder>` | Scores saved plays again without playing |
| `grade.py --update <folder>` | Makes only the plays that are new or changed, then scores. That build has to be in `C:\workspace\exports\project` |
| `grade.py --stamp <folder>` | Notes what a result or model run was made from |
| `grade.py --status <task folder>` | What is out of date, and the least to redo |
| `test.bat` | The real thing: builds, plays, writes `reward.json` |

Copy `tests\` to `C:\tests\` before each check. Afterwards move `C:\logs\artifacts` to `results\<build>\` in the task's
folder, stamp it, and keep that build's project beside it: `--update` needs it at `C:\workspace\exports\project`.
`--stamp` and `--status` run from the package folder, the others from either.

**Derive the verifier from the comparison.** Start with the player outcomes the brief values across
all systems, including ties. Collapse related observations that establish one outcome. Keep distinct
successes independent. A source difference or a frame is evidence to investigate, never a point by itself.
Specify the smallest deterministic play and observable consequence that distinguish success from the
plausible failure. Only explicit deliverables may depend on implementation evidence. Keep build names,
private comparisons, maker comments, source fingerprints and model judgments out of runtime grading.

Use the existing proof controls to challenge each proposed measurement. Where relevant remove the
event, degrade its execution while retaining presence, and vary a legitimate implementation. Change one
thing at a time. Check the intended verdict changes and unrelated credit survives. If a shared signal can
earn several awards without the corresponding results, replace the signal or consolidate duplicate credit.
Compare actual item decisions on both builds with the recorded predictions. Resolve conflicts using
observable evidence, including mistakes in the prediction. Preserve original predictions and document
corrections. Never fit weights or cutoffs to the score gap, nor require a gap where both perform equally.

**Rubric requirements.** Tasks that break these are rejected:

- **Use one criterion per independent outcome.** Give each an `id` (R01, R02, ...), one primary
  dimension and a weight of **10, 7, 3, -3, -7 or -10**.
  Nothing else is allowed. 10 is for the core of the game, 7 for what clearly matters, 3 for finish.
- **P0 (BLOCK)** if fewer than two items weigh +10. Include at least one deduction. Deductions total less than half the points.
- **P0 (BLOCK)** if the rubric or grader breaks the scale. A `gradient` item describes exactly 0, 0.25, 0.5, 0.75 and 1
  in `levels` and awards only those steps. Mark unreachable steps unused. A `binary` item omits `levels` and awards only 0 or 1.
- Publish every limit that decides points in `instruction.md` or `environment/inputs/`, including pass marks,
  tolerances, counts, times and each step boundary. Disclosing item weights, rubric IDs, grader code, file names
  or paths, answer keys or measurement methods is a **P0 leak**.
- Multiply each signed weight by its awarded level, sum and divide by the fixed sum of positive weights.
  Floor the result at zero. Preserve credit for unrelated successes.
- A deduction is for a fault that was seen. Never reward and deduct for the same thing, and never add a deduction only to
  lower scores.
- Every line of the instructions is scored, or says "not scored in this version". Nothing is scored that isn't in
  `rubric.json`.
- The core of the game is proved by playing it with normal input. Never set the score or the win yourself.

| `dimension` | For |
|---|---|
| `完整性` | Completeness: it builds, starts and has what was asked for |
| `可玩性` | Playability: the controls work and the goal can be reached |
| `需求对齐` | Does what the instructions say |
| `美观度与表现质量` | Looks, animation and sound |
| `游戏设计与体验` | Challenge, pacing and feedback |
| `工程与运行质量` | Runs steadily and can still be edited |

**How to choose them well:**

1. Map the numbered requirements to independently valuable outcomes before piloting. For each
   proposed item describe a plausible game that delivers one result but misses another. If the first
   still deserves credit, split them and test each independently. A jump, a dodge and a roll can work
   separately. Input, contact and recoil may together corroborate a single hit. Do not award one item
   per observation, or let one failed route silently erase other successes. Check across IDs for overlap.
2. Choose the scale after splitting. Use binary for clear-cut outcomes. Prefer gradient for degrees
   of quality that can be distinguished reliably. Anchor all five levels to concrete events or frames
   for the same outcome. Define the measurement or anchored judgment, boundaries, tie rules and controls for
   adjacent levels. For negative items higher levels mean more observed harm. Never award a quarter
   per unrelated feature. A measurable quantity can be objective and gradient. An anchored quality
   judgment can be subjective. For visual judgments follow [the Sol protocol](visual-judging.md).
   There is no quota to fill. The kit caps LLM-dependent points at 20% of total positive weight.
   List their IDs in tests/grader/sol_items.json, default []. Only positive Subjective gradients qualify.
   Inspect checks.py for indirect model influence, including frame selection, shared inputs and gates.
   Reject any undeclared path or model-dependent deduction. Run grade.py --check-rubric before lock
   and after edits. Record the reported fraction and each judged ID in the private audit.
   If only a meaningful yes/no boundary can be measured, explain why. Resolve unmeasurable requirements
   before locking. Do not infer missing evidence means poor quality.
3. Before validation, review the whole allocation by dimension and outcome. Document the importance of
   each outcome and keep core play dominant. Do not multiply an old weight across its children. Keep
   the previous ID mapping and explain revisions. A material redesign creates a separate revision
   to validate from Stage 4, never an in-place Stage 5 adjustment to a scored attempt.
4. Run `python review_rubric.py --task <task folder> --draft` on the proposed rubric. The private
   rubric-review.json preserves unchanged decisions. Use it as the rubric portion of checks.md.
   For each item fill requirement (brief reference), outcome, independence (counterexample or why
   the evidence is inseparable), observations (a list of distinct claims checked), scoring_rule
   (how observations and routes determine one level), missing_evidence (how to distinguish a failed
   action from a failed measurement), scale_reason and evidence (plays, controls and anchor references).
   For a binary with multiple observations, fill partial_case with a mixed result, its expected credit
   and why keeping this boundary is justified. Split or graduate the item if that result is unfair.
   Mark decision verified only after testing. Refresh earlier private records on a separate revision.
   Keep these fields out of the rubric. Open or stale rows return 1. Run again without --draft before locking. Wording
   flags are prompts. Inspect every item even if unflagged. This complements grade.py --check-rubric.

- In `checks.md` link each rubric ID to the requirement, the play and the observed result that earns credit.
  Describe a defective implementation that could produce the same signal. Demonstrate how the check rejects
  it or use stronger evidence. A marker existing cannot establish legibility, or a moving outline establish
  grounded footwork. Demonstrate that a nearby failure changes only the intended outcome.
  Keep the rubric dimensions, weight choices, level definitions, deductions and arithmetic unchanged.

- **Pay for things working in play, not for things existing.** A file, a model or a word on screen earns next to nothing
  by itself. The mode's file says how to split the points.
- **An item that any build would pass tells you nothing.** Take it out.
- **Score a new asset in the running game.** It is there, it is the right size, it does its job, and it isn't a plain
  shape or a supplied asset under another name. Don't score whether it is pretty, or how it was made.
- **Accept other ways of building it.** Never look for a name, a layout or a kind of button the instructions don't give.
- **Don't take points for using or replacing supplied assets,** unless `supplied.md` says that one may not be replaced.
- **If a check is stricter than the text, change the check.** Leave room in every pass mark: don't take it straight from
  the finished version.
- **If a check needs an exact size the model was never given, loosen the check or drop it.** Publish required limits before locking the brief.
- **Keep capture and scoring rules deterministic.** Freeze measurements, anchors, seeds, tie handling
  and weights before validation. Use deterministic probes by default. Only the verified visual evaluation
  route above may supply a runtime visual judgment. No live human decisions or other services.
  Measure each outcome from the played result. For
  example, a flash alone cannot prove a damaging hit. Check contact, the target's response and a miss.
  Use repeatable observations for visual quality. Pixel changes alone cannot establish artistic merit.
- **Challenge the evidence.** During authoring, replay the scoring code on a private copy of a failed play
  with plausible success rows substituted for the game's status. The claimed outcome must still earn zero.
  Preserve the real record. If the capture itself failed, report an infrastructure error instead of scoring it.
- If something never came up in one match, look at another before failing it.
- **Count the plays.** Say how many were planned, finished and broke. One that didn't finish is not met: it is never left
  out of the sum, so too few matches can't earn full points.
- **One fault costs once.** A crash that already lost an item its points is not a deduction as well.
- **Look at the peak as well as the average.** A short burst that breaks the rule disappears in an average.
- **Check that the test happened before you call it failed.** If our key never reached the game, that is the checker's
  fault: stop with an error, not a lost point. If the key arrived and the game did nothing, it isn't met.
- **No evidence is never a pass.** "No overlaps found" counts only if there were things that could overlap. An empty list,
  a missing picture or a match that never ended earns nothing.
- **No item reads another item's result,** and none can cancel, cap or scale the points of the rest.
- **Reading words off the screen is the last resort.** Back it with something else, and allow for O and 0, or 1 and 7, being
  mixed up. Read a number from all its pictures: use it only if most can be read and those all agree. Blank, unreadable
  and 0 are three different answers.
- A check that breaks stops the grade with an error. Handle a play that crashed or is empty, and say why in the result.
- **Score visible defects in this verifier.** There is no separate visual pass. Inspect normal gameplay,
  transitions and menus for flicker, clipping, mesh gaps, broken poses, disappearing geometry and cut-off
  text. Include small visible faults. Use a short sequence around the event to distinguish a real defect
  from occlusion, intended effects, creative variation or capture errors. A brief fault can be real.
- Map each confirmed in-scope fault to the affected outcome. It must cost credit exactly once. Use the
  applicable binary failure, a lower anchored quality level, or a permitted independent deduction.
  Respect the mode's scoring rules. Match the consequence to severity, duration and impact on play.
  Repeated frames and camera angles corroborate one fault. Preserve unrelated successes.
- For example, a strike can land while the blade visibly cuts through the attacker's helmet. Test swing
  quality separately from damage. A projected overlap alone cannot prove penetration. Compare another
  view or adjacent frames and challenge the detector with a visually valid near miss.
- Before locking, show in the existing controls that a visible fault loses credit and a clean alternative
  retains it. If the verifier misses the fault, improve the measurement or visual anchors and repeat the
  control. Keep unresolved coverage open in the audit. Never assume a later reviewer will adjust a score.

### Let the maker set the pass marks that are a matter of taste

Some pass marks have no right answer: how far the ball runs ahead at a sprint, how much a foot may slide, how close the
light must be to the pictures. Don't guess these. Show the maker and let them draw the line.

Compare like units and contexts. Publish the maker-approved tolerance and use it in the checker.
A feature-presence test
cannot replace a calibrated test of its quality. Follow [maker decision controls](calibration.md#maker-decision-controls)
on every revision. Check that changing only the calibrated property changes actual item credit.

1. **Review existing evidence first.** Reuse an explicit maker decision on an equivalent comparison with
   the same units, context and acceptable boundary. A preference between two games alone gives no numerical
   threshold. Skip settled or objective questions. For unresolved items ask when all three are true: a person can see or feel it
   straight away, reasonable people could draw the line in different places, and where the line is would decide whether a
   real attempt gets the points. There is no set number: most tasks have some, a task about feel has more, and a task about
   rules may have none. Don't ask about sound, or about anything with a plain right answer, such as the score going up by
   one. Write in `checks.md` which items you asked about, and for the other close ones why you didn't.
2. **Use one ladder per adjustable quantity.** Use the same packaged build and change only one setting.
   For a one-sided question, use the original and four increasingly large steps to plainly wrong. When both
   extremes can be wrong, put four steps on each side of a single shared original, ordered from low to high.
   Render that original once. Combine only identical scenarios, inputs, seed and camera. Keep distinct effects
   separate. Never rebuild for a ladder. If a setting cannot change at launch, leave it out, use a generous
   pass mark and disclose it in the report.
3. **Show them in order on one page**, numbered, and say exactly what changes. Same moment, same seed, same camera. Use
   pictures for looks and clips of a few seconds for movement. For how something feels, see below.
4. For two sides ask "Which range would you accept?" Record the lowest and highest acceptable settings.
   For one side ask "Which is the last one you would accept?" Keep provisional reviewer answers private.
5. At each boundary put the pass mark halfway between the accepted setting and the adjacent rejected one
   in the check's measured units. Record both boundaries independently and the maker's words in `checks.md`.
   If the accepted settings have gaps, investigate the comparison before treating them as a continuous range.

**Feel is decided by playing.** The clips only narrow it down: from them the maker says roughly where it goes wrong. Then
they play the two settings bracketing each boundary, one straight after the other, and say whether each is
acceptable. If both are or neither is, they play the next one along. If the clips all look the same to them, start with
the middle setting and work outwards.

On each side separately, extend an accepted extreme or add a smaller step when the first change already fails.
Reuse existing clips. Ask once more at most, then use the best answer you have and say so in the report.

Put all the rows on the same page, so they are asked once. Include the agreed pass mark in the instructions.

### Have another agent audit it

Before you prove it, and always before stage 5, let GPT-6.2 Astra try to break the task, once. The agent that wrote a
checker doesn't see its own mistakes, so this is never the chat you are working in. Start a new Codex chat in an empty folder
with what the model gets, the plays, the checks and the rubric: never the finished version, the scores, model runs or your
notes. Ask for all of it in one go:

- What is unclear, contradictory or impossible in what the model gets? Does anything give away how it is marked?
- What does the text promise that nothing checks? Does any check pay for the wrong thing, or the opposite of the text?
- How could a correct game, made another way, lose points? Go through every item.
- Could one result fail while another loses its earned credit? For each item challenge independence,
  duplicate credit, the scale and whether adjacent levels are distinguishable from recorded evidence.
- What is the cheapest way to a high score without doing the work?

For every claim it has to give an example: a correct version that would fail, or a bad one that would pass.

**Resolve each claim with evidence.** Keep the existing independent audit. In private `audit.md` record
every claim using the [calibration format](calibration.md). Test the example against the text, code or
saved play. Close it only as fixed and demonstrated, or demonstrably immaterial. Log contested or partial
claims as open until resolved. Batch fixes, then confirm them against controls. Tell the maker what changed.

Delete that chat's folder before a model run. Astra is tested on this task too, so it must never find the audit.

### Prove it

Zip the package, unzip it somewhere new, and do all of this from that copy, so that it also proves nothing is missing. Put
its `environment\inputs\` at `C:\workspace\inputs\` and its `tests\` at `C:\tests\`. Deliver the finished version with
`solution\solve.ps1`, and make the other builds from copies of it.

| Build | Check | Should score | If not |
|---|---|---|---|
| The untouched start | full, once | 0, and `grade.py --baseline <its results>` passes: no item pays it a point or charges it one | The checker pays for what was already there, so it doesn't measure the change |
| The finished version | full, once, last | 1.0. At least 0.95, with a reason for every lost point | The checker is too strict |
| The shortcut a weak model would take, or the right words and status rows with nothing behind them, whichever is the likelier cheat here | quick | low, and 0 on every item it claims | It believes what the game says |
| One thing broken, almost right rather than missing: two builds, on the two items that matter most | quick | each loses the points you predicted and no others | One fault is charged in several places, or not at all |
| One more, from the mode's file | quick | as it says there | |

- **The start is the baseline:** what it does shows what the change has to add, and its numbers say what "as before" means.
  It has to earn its 0 from the checks. Never make the checker recognise it and give 0.
- **Write your prediction down before each run:** which items lose points, and how many. Compare item by item, not only the
  total: two mistakes can cancel out. Break something with a start option when you can, so you don't have to build again.
- Reuse the reference and first attempt for contrasting cases. The attempt may be correct on some
  requirements and defective on others. Preserve the required controls above. Add another variant only
  for an unresolved material question that existing plays, clips or start options cannot settle.
- **Run the mode's quick controls first.** Do the two full checks when nothing is expected to
  change. Keep their results for `evidence\`, and keep this unzipped copy: the final zip is compared with it.

The quick scores are estimates, so one within 0.05 of its limit counts as over it.

**Stage 4 only, before the verifier is locked.** If a controlled validation build misses its prediction,
inspect the individual items. Fix a check that measures the wrong thing. Change an item's weight only
when the controls show that its weight misrepresents the importance of the published requirement.
Use only the permitted weights and keep the scoring formula unchanged. Record the evidence
and reason in `checks.md`, then rescore the saved plays. After two failed fixes reassess the evidence
or the design. Do not silently drop an obligation. Escalate an unresolved material gap before locking.

**Stage 5 uses the locked weights.** Never adjust weights, pass marks or checks to move a model's score
across the eligibility cutoff. If the fairness review exposes a measurement error, correct the check
and revalidate it consistently across all affected builds and model attempts.

For numerical cutoffs, run a local threshold audit on repeated positive and negative controls. Review every
flag. Report unresolved gaps, and never change the line to force a desired score. A second rescore of the
same recording checks deterministic code but cannot measure variation between plays.

**Lock it when** the independent-outcome review passes, all required controls match their predictions and the [stage 4 calibration check](calibration.md)
passes. Test fresh Sol calls separately where used. Record limitations that cannot affect a verdict.
Rescore the same saved evidence including stored judgments twice and compare each item's
decision and the reward exactly. Repeat the critical plays from the same seeds and inputs in a fresh process.
Investigate any different verdict before locking. Record both checks in the private report.
