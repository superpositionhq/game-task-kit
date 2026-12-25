---
name: task-from-game
description: Turns a working Unreal game into hard tasks that test an AI coding agent, on the maker's own Windows PC. Use when a game is finished and its maker wants to make a task from it. Makes maintenance tasks by default (add a feature to the game or fix a bug in it without breaking the rest), and whole-game tasks when told to. Works in stages that are locked in order, most expensive to change first, tests the task locally on GPT-6.2 Astra (with local Claude Opus optional) and packs it in the Harbor format for SP Lab.
---

# Make a task from a game

## First rule for every task — keep evaluation private

Write every developer-facing file as a normal game development assignment. This applies to
T1, T2 and T3, including existing drafts and revisions. Never paste this authoring guide into
the assignment. The developer needs to know what to build, preserve and deliver. Keep the
fact that this is an RL task or benchmark, model identities, item weights, penalties,
rubrics, judges, hidden cases, probes, test routes and measurement methods private.
Do not hint at them through warnings, filenames, comments, sample data or examples.

State every required outcome and constraint fairly. Include real gameplay numbers, required
interfaces, offline rules and paths. Describe ordinary play and reproduction steps from the
player's perspective. For maintenance, identify protected behavior and any exact tuning that
must remain unchanged by referring to the supplied starter. Keep the method for comparing
implementations private. Never turn an unpublished expectation into a scoring requirement.

Before sharing a draft, launching a solver or packaging, review the complete developer view,
including the brief, attached documents, starter source and comments, asset notes, filenames
and archive contents. Run `grade.py --check-text` and inspect the files it cannot read.
Ask whether each detail helps a developer implement, reproduce or deliver the change.
Move evaluation-only details to private author notes or the verifier. Recheck after edits.

You are helping a game maker whose game works and is good to play. Turn it into a task, prove the task works, test it on
two models and pack it. You do the technical work; they play, judge and decide.

**Keep going between updates.** Before ending a turn, ask what you would do if the maker said “keep going”.
If that step is already authorised and no required review or approval stands in the way, do it now.
If it is blocked, check for other authorised work before ending the turn. A pending desktop slot
blocks only work that needs the desktop. Start the next independent task in the same turn.
For example, when desktop tests finish, tell the maker the PC is free and continue checking the saved evidence.
If work remains and you must stop, say exactly what you need to resume.

**What a task is.** Another AI model gets instructions and a starting project, and has to do what is asked in one go with
no help. A **checker** then builds what it made, plays it and scores it from 0 to 1. A good task is clear, possible and
hard.

**Every task has two ends.** The **start** is the project the model is given. The **finished version** is the same
project with the work done well. The task is the gap between them.

## Which kind of task

| Mode | The start | The finished version | Read |
|---|---|---|---|
| **Maintenance** (default) | A working, playable game | The same game with a feature added, a bug fixed or its art repaired | `maintenance.md` |
| **Whole game** | An empty project | The whole game | `whole-game.md` |

For maintenance, run the [T3 readiness review](maintenance.md#readiness-before-extraction)
before task preparation or changing the game. If asked only to assess readiness, report the decision
and stop there. Resume from the existing private copy if preparation is already underway.

Make maintenance tasks unless the maker says they have been assigned a whole game. Don't offer the choice and don't
switch by yourself. If no candidate is ready, follow the readiness decision before proposing additions. Read only the file you need.

If there is no finished game yet, read `build-game.md` and make one first.

## The rule everything follows

Some things cost far more to change than others. Most expensive first:

| | If this changes | Redo |
|---|---|---|
| 1 | The finished version | The maker's approval, its own results and the builds made from it. Often the text too, and then row 2 |
| 2 | What the model gets: instructions, pictures, the start | Every model run, and every check that relied on it |
| 3 | A play, changed or added | That play only, for every build and model run (`grade.py --update`) |
| 4 | A check, a pass mark or the points | Score the saved plays again (`grade.py --rescore`). Nothing is played |

- **Get the expensive things right first time.** Each stage below ends with a lock. Don't go on until everything in its
  list is true.
- **Before the first lock, change anything that makes a better task.** Move the start, move the finished version, deepen
  the change. After it, fix a problem as far down the table as you honestly can.
- **Never change the finished version, a pass mark or the points just to get a different score.** If the text is unfair,
  fix the text.
- Keep `locks.md`: what was locked and when, and for every lock you open again, why and what it cost.

### Redo as little as possible, as late as possible

Don't work out from memory what a change affects. `grade.py --status <task folder>` compares every saved result and model
run with how things are now, and names the least that has to be redone.

- **Reuse recordings first for local repairs.** Before launching the game again, identify what changed and which
  observations are missing. A failed score can leave a complete set of usable plays. Follow
  [Recover a local run](checker.md#recover-a-local-run) even when `--status` says there is no score.
- **Test a single check before rescoring everything.** While iterating on one rubric item or reader fix, run
  `grade.py --rescore <folder> --only R04` (or several IDs) on the saved plays. It writes a diagnostic
  `partial-rescore-*.json` without touching the full score. Once the affected checks pass, run one full
  `grade.py --rescore <folder>` on every affected build. Collect only missing or changed plays. If the evidence
  still fits, keep the game closed.
- **Short probe before a full capture.** Before spending a multi-minute capture or desktop slot to test a new
  timing, route, combat spacing or camera angle, run a short isolated probe (15–30 seconds, off-screen where
  possible) to verify that the action, contact or prompt actually triggers.
- **Before a full run**, record which question the existing evidence cannot answer or which clean validation
  the release requires. Run required quick controls first. Keep local iteration separate from fresh validation.
  Before a model run, a fresh agent reads the new text without having to guess.
- **Skip what can't change anything.** If a fix can't move a score across a limit or change whether the task is fair, do
  it with the next redo, or before packing.
- **Preserve scope.** Never drop a disputed item to close an audit or change a result. Resolve material ambiguity
  before lock 2. Reopen that lock if the public task has to change. A typo that cannot affect a solution needs no rerun.
  Stamp the runs again (`grade.py --stamp`) so `--status` stops asking, and say so in the report.
- **Don't go round in circles.** A check that has been fixed twice and is still wrong is dropped. If the finished version
  or the text has to be opened a second time after a model run, stop: read the whole thing afresh, and tell the maker
  what keeps going wrong and what it would cost to go on.

## Before you start

**Work it out yourself; don't ask.** Find the game, how it starts and what was hard about it from the folder you are in, its
`setup.md` and `AGENTS.md`, the git history and the Codex chats. The defaults are maintenance tasks, all the stages, and up
to 12 hours for a model run, which is the evaluation limit. Ask only if you can't find the game, or find two that fit.

One thing needs a clear yes, once: **a local model run uses their Codex allowance, keeps the PC busy for hours and has
full access to it,** because it has to build the game. Explain this before asking.
The required local model is `gpt-6.2-astra` in Codex, and it must score under 0.70. Running `claude-opus-5-5` locally
in Claude Code is optional (never a blocker—SP Lab runs the broader multi-model suite on the cloud after upload).

Then check the PC: Unreal Engine 5.8, space for at least six copies of the project and its builds, no other editor or
build running, and `gpt-6.2-astra` in the Codex model list. If it is missing, ask us; don't swap it. Only install or
configure Claude Code if the maker already has a Claude plan and wants an optional local Opus run. `C:\workspace`,
`C:\tests` and `C:\logs` must not exist yet, because the task uses exactly those folders. If one does, ask before you
touch it. Everything runs on this PC: no virtual machines, no rented ones.

**The folders.** Make `<game>-task` beside the game:

```text
<game>-task/
  game/            a copy of the game, with its history. From now on, work here only
  <task-name>/     one for each task
    package/       a copy of template/ (beside this file): what is sent
    results/       one folder for each build that was checked
    runs/          one folder for each model run
    checks.md  locks.md  first-look.md  calibration.md  audit.md  report.md
  ideas.md         every task idea for this game, used or not
```

**One game can give several tasks.** If `<game>-task` is already there, this isn't the first: read `ideas.md` and the
instructions and report of every task in it before you look for the next one. Never suggest something that was already
used or turned down, or the same difficulty in another form. Write each idea in `ideas.md` as soon as you suggest it: what
it is, what makes it hard, and whether it was chosen, turned down (by whom and why) or is still open.

**Never change the maker's original.** Work in the separate task copy on the same PC. One drive is enough.
No extra checkpoint, backup or cloud storage account is required. Keep the original, reference solution, private
notes and prior runs out of the model's workspace.

## Get the game ready, once for all its tasks

- **Play the packaged game yourself** for a full round, with real key presses, and look at the pictures. The maker has
  already played it, so don't ask them to again. It has to have a full loop: play, win or lose, try again. Fix what is
  broken, unless it is going to be the task.
- **The project file has to be called `UEGame.uproject`.** Rename it. Its C++ module can keep its name.
- **Every asset may be passed on as a source file.** Read `asset-rules.md` and check the game's `assets.md` against it: a
  row for every asset from outside, with its licence. If the list is missing, make it. Replace what isn't allowed before
  stage 1, in both ends.
- **Later chats follow the asset rules too.** If the game's `AGENTS.md` doesn't point to them, add the lines from section 2
  of `build-game.md`.
- **Keep the PC online.** Do not request, run or schedule a network isolation test. The game must work
  without downloads or online services. Build, package and play from a clean copy. Check the project, settings
  and logs for dependencies outside the supplied files and allowed tools. Fix missing dependencies and run
  the asset check in stage 2.
- Restart three times in a row, use every menu, and quit. Nothing breaks.
- The same start with the same seed plays out the same way twice. If that can't be fixed safely, check results over
  several plays.
- It builds with the checker's own tool, `tests\grader\shared\win_package\package.py --project <file> --out <folder>`.

Inventory what ordinary play can already show. Match important actions to input logs, camera views, sound,
contact or movement observations and expected consequences. Try the existing probes first. Record gaps in
`checks.md`. A status flag by itself cannot establish quality. Keep private instruments out of the hand-back.

**When the task depends on how a body moves**, try a short action in the finished game. Can you identify
the moving parts, follow them on screen and measure the outcome across different rigs? Reuse existing
observations if they suffice. Otherwise add [pose recording](author/PoseTrace/PoseTrace.md) to a working
copy of the reference before locking the two ends. Map only the roles, attachments and events the feature
needs. Check that recording leaves play unchanged. In a maintenance starter expose only what already
exists. Keep a whole-game starter empty. Never give away the missing character, motion or repair.

Then add what the checker needs. Both the start and the finished version get it (for a whole game, only the finished version):

- **Start options:** go straight into a match or level, set the random seed, choose the starting situation, play for a
  set time, then exit.
- **A status file,** one JSON row at least every second, also in menus: the time, the phase (menu, playing, paused, won,
  lost), the score, and the few things a rule depends on. Its last row has the phase `ended`. It says what is true in the
  game, not what should be true.
- **An input file** the game can be started with: key presses and mouse moves with their times, sent through the game's
  own controls. Plays without a window need it.
- **Fixed cameras** for pictures, and **a window title** that won't change.
- **Values that can be changed at the start,** without a rebuild, for the few things that matter most and are a matter of
  taste, such as kick power. Only in your own copy of the finished version: never mention them in the instructions.

## Stage 1: choose the task and lock both ends

The mode's file says how to find the task and make the two ends.

**Push the finished version well ahead before locking.** Don't settle for a reference that merely checks the boxes and rely
on a thin gap against a one-shot model. A rough or barely-working reference forces the verifier to either weaken quality
checks so the reference passes or hunt for fragile, reference-specific differences. Before locking Stage 1, push the
finished version's craft far ahead—using additional model passes and hands-on human review as needed to tighten movement
feel, animation, visual clarity, audio feedback, collision, and edge-case reliability **strictly within what the public
brief asks for**. A clearly superior reference gives the verifier more fair, player-visible ways to separate real quality
from a weak imitation while keeping the reference effortlessly at 1.0. Express every player-visible quality expectation in
plain player terms in `instruction.md`; never grade against unpublished flair, private constants or exact stylistic mimicry.

**Lock it when:**

- **You can say what makes it hard in one sentence, and it is an interaction between systems.** "There is a lot of it" and
  "it is fiddly to set up" don't count.
- You have named the shortcut a weak model would take, and how a test would catch it.
- For each central outcome you can explain what a convincing result, a superficial imitation and a material
  failure would look like in play, and how to distinguish them using repeatable evidence. Use existing
  examples or a written prediction. Do not build three versions. Rework an unmeasurable core task here.
- Both ends build from a clean copy, and both packaged games start and play.
- **The maker has played this finished version and says the work is done well.** If it is simply their game as it is now,
  they already have: don't ask them to play it again. Ask only if you built or changed something in it since.
- You know which things matter most to the maker, from their chats or from what they said when they chose the task.
- Whole games require at least one meaningful asset from scratch. In T3, require a new asset only
  when the requested change needs it. Check the supplied assets and offline tools for both ends.

Then copy the start to `package/environment/inputs/assets/starter/` and the finished version to
`package/solution/project/`.

## Stage 2: lock what the model gets

For T3, follow the [maintenance instructions](maintenance.md#the-instructions) and the four sections
of the supplied template. Keep the existing entry point and specify the editable copy, dependencies and
protected behavior. No new design document is required.

**The instructions**, `package/instruction.md`. Number every requirement. Keep all requirements mandatory.
Leave the order of implementation to the developer. Give each "don't" its own paragraph. If exact controls or file
formats make it long, put them in `environment/inputs/assets/GDD.md` and point to it.

Make the visual requirement explicit in the public brief. Whole games must be free of defects visible
during normal play. Changes must fix requested visual faults and introduce no new ones. Keep valid art
styles open. Describe player expectations without revealing private test cases.

**If the task needs pose recording**, include the interface in `instruction.md` **before the first attempt**.
For example, “Support pose recording during replay. Map the listed roles to the parts you actually draw.
Record their final transforms, attachments and action changes on the gameplay clock.” Name the relevant
roles and events and explain how to request the recording. Supply the format, a small neutral example
and an optional [C++ writer](author/PoseTrace/PoseTrace.h) beside the starter. List them in `supplied.md`.
Leave bone names, rig design and animation technique open. Keep reference traces and
[the measurement rules](checker.md#measure-animation-across-rigs) private. If this requirement would
change an earlier attempt, repeat that attempt under the revised brief.

Keep solver wall time in `task.toml` and the launch settings. Check they agree before launching. Leave it out of
the game brief unless the evaluation specification expressly requires disclosure. Do not assume the solver sees a clock. Keep
in-game time rules and the direction to export working versions throughout development.

**Reference images are for T2 only.** For T3, never give the solver reference images, even as
optional style guidance. Keep screenshots and renders of the finished change private. Describe
the desired change in words and use the editable starter as the style baseline. Follow the
[maintenance input review](maintenance.md#the-instructions) before any run and again before packaging.
For T2, follow [whole-game.md](whole-game.md) and state what each picture must convey.

**What is supplied**, `environment/inputs/assets/supplied.md`. The model must work without downloads. Everything it needs comes with
the task, except any assets explicitly requested for creation. It may use every asset and animation it is given. List them all, from the project's `assets.md` and what the
maker made: what it is, where it is, where it came from with its licence, and whether the model may replace it. One row
can cover a folder if everything in it has the same answers. Say "may not be replaced" only for what the task or the
checker depends on, and say why. Identify any requested original assets separately in the instructions.

**Write the play before reading out constants.** For every quantity, ask whether two equally good games could
differ here. If so, describe the outcome instead. Default to relative placement, visible cues, reach and pace.
For example, require an approach that alerts one opponent alone and another that alerts both. Check both routes
using the submitted layout. Check interaction beside a valid object and clearly out of reach. Never substitute a
hidden reference radius, path, frame count or speed. Adding "about" does not fix unnecessary precision.

Keep a number only for a genuine rule (what decision changes at another value?), an external interface (what
would fail to interoperate?), or a documented specification constraint (where is it specified?). A source constant,
the reference's appearance or a convenient replay script is insufficient. This applies to the GDD too.

Before approval run `python review_numbers.py --task <task folder> --draft` from the kit. It lists candidate
sentences from the instructions and GDD in private `number-review.json` beside `package`. Rewrite unnecessary
values in the public files. For each retained sentence set `kind` to `rule`, `interface` or `client` and
`reason` to the specific consequence or source for each quantity. Refresh the draft after edits. The local
launcher refuses missing or stale decisions. This scan cannot judge intent or find every number. Also review
quantities written in words, other public files and all proposed observations in `checks.md`.

**Apply the first rule again at Stage 2.** Review
everything the model gets: the instructions, a design document, `supplied.md`, the notes on the pictures, and any document
inside the starting project.

- **A rule of the game stays, with its number,** even if a check tests it: "the keeper may hold the ball for 6 seconds",
  "first to five", "the shield costs 50 gold". The model can't guess these, and a player would be told them.
- **How close is close enough comes out:** "his foot is within 5 cm of the ball", "the restart comes after 6 seconds, give or
  take half a second". Say what should happen: "his foot meets the ball". If a check isn't fair without the number, loosen
  the check or drop it.
- **Not sure?** Ask whether the number is how the game works or how we measure it. Only the first may stay.

`tests\grader\grade.py --check-text` refuses the plain cases and lists lines that might be one. Read each of those and
decide with the rule above.

**Run it as soon as you have written or changed any of those files,** not only before a model run. `run_model.py` runs it
again and won't start the model while it refuses. **Never let that pass in silence:** tell the maker straight away that it
stopped, which file and line, why, and the wording you are changing it to. Then fix it and carry on.

**Say what ends a round:** what is a win, a loss and a draw. **Be careful with "never" and "always":** if the finished
version breaks the rule even once, the rule is wrong.

**Any tool may be used to make the game; the task may only count on what the final machine has:** Unreal 5.8, Blender 5.2,
and Python with NumPy, SciPy and Pillow, with no network. Name the ones it needs in the instructions and in the report,
because the evaluation environment must include anything beyond Unreal. They have to be on this PC too, as `blender` and `python`,
before a model run.

**Lock it when:**

- `--check-text` passes. The fresh reader sees only a development brief and its inputs. Resolve all
  disclosures, including references to evaluation in starter files, before approval.
- `python review_numbers.py --task <task folder>` passes. Have the fresh reader challenge retained precision
  before seeing private reasons. For each disputed value, describe a fair alternative and how the check accepts
  it, or identify the explicit rule it would break. Resolve disagreements before asking the maker to sign off.
- Every line is true of the finished version. Read each one with the packaged game running.
- Before locking a task whose route depends on timing, layouts or player choices, plan alternative routes.
  If this kit includes the experimental reactive adapter, read `reactive.md` before considering it.
  Decide how to observe and reach the relevant conditions across valid implementations. Publish any new
  observation and input interface before the first attempt. Keep the measurement method private.
- Demonstrate a full success and a reachable failure with ordinary controls or equivalent replay on the packaged
  reference, including recovery where offered. Developer shortcuts may help debugging but cannot establish this.
- `checks.md` maps each numbered requirement to an observable player outcome, the evidence to save and
  a plausible false positive. Cover quality as well as functionality. Express important differences in
  the public brief in player terms, including required tolerances. Resolve gaps before lock.
- The start holds no part of the answer: nothing in its code, settings, names or history gives it away, and no copy or
  early version of the asset the model has to make.
- `grade.py --check-assets` passes: both ends hold every asset they use, and `supplied.md` lists what the model is given.
  Run it as soon as both are in the package. If it stops, tell the maker what was missing and fix it.
- A fresh agent, given only these files, has listed what it would build and what it would have to guess. Nothing scored
  is in the second list.
- The maker has read the instructions and agrees with them.

## First look and first review, before you write a checker

The checker is the slowest part to make, so find out first whether the task is worth one.

1. **Run Astra once** on the task with `run_model.py` (stage 5, steps 1 to 3; there is no checker yet, so no score). Read
   its log after about 20 minutes: if a file is missing, a tool doesn't work or it has misunderstood the text, stop it,
   fix that and start again under a new name. Otherwise let it finish.
2. **Read the whole run, from the first message to the last,** before anyone judges the game. Write in `first-look.md`, with
   the lines of the log that show it:
   - what it understood the task to be, and its main decisions and why it made them;
   - where it was misled, guessed, or read a line differently from how you meant it;
   - where it got stuck, how long for, and whether the cause was the task, the tools or its own work;
   - what it never tried, what it gave up on, and why it stopped;
   - whether it found a shortcut or the start gave the answer away;
   - what the commands and their outputs show about access to the original game, task copy, solution,
     private checks, other runs or chats. Cite the evidence for any suspected leakage, even on a low score.

   Then say for each problem whether it was fair: the model understood and couldn't do it, or the task let it down. Fix
   what the task did wrong: the text, the start, a missing asset. If a fix would have changed what the model did, this run
   no longer counts: fix everything first, then run it again once. If it only makes a line clearer that it had understood
   anyway, keep the run.
3. **The maker plays what it made** and answers one question: is it as good as the finished version?
   - **Yes:** the task is too easy. Deepen it or choose another, and start again at stage 1.
   - **No, and the gap is already clear:** reuse the maker's comments on what worked and what fell short. Ask only about
     material gaps. Before writing checks, follow [playtest calibration](calibration.md) and record the expected
     distinctions privately, including positive examples and withdrawals. Keep the run for stage 5. Never derive a pass
     mark or a target score from the model's result.
   - **No, but Astra's flaws feel hard to capture fairly because the reference itself is still rough or too close:** push
     the finished version further before writing the checker—raising its polish, responsiveness, visual finish and
     edge-case handling strictly within `instruction.md` (using extra model iterations and human review)—so a strict, fair
     verifier has clear player-visible separation without overfitting to private reference details. Keep every requirement
     stated in `instruction.md` (if a player-visible quality bar was unsaid, state it in plain player terms and reopen
     Lock 2). Re-record the maker's playthrough if the finished version changed.

   That is all they decide. Whether it went wrong for a good reason is decided during review.
4. **They record themselves playing the finished version:** one round, from the menu to the end, with no cuts and the
   change being used. Tell them how: start the game, press Windows + Alt + R, play, and press it again to stop. The video
   is in their `Videos\Captures` folder. Check that it shows the game and not a black screen.
5. **Make `first-review.zip`:** the video, the instructions, `first-look.md`, what the maker said the first model run got wrong, and two sentences from
   you: what makes the task hard, and the shortcut a weak model might take and how a test would catch it. Then hand it to
   the maker for review submission.

**Stop there until review feedback arrives.** Reviewers decide whether to proceed, adjust the task, or pick another. Don't write the checker before
that.

## Stages 3 and 4: the checker

Read `checker.md` now, not before. Stage 3 compares the two implementations across the full brief, then
locks the resulting plays and evidence. Stage 4 derives independent outcomes from that comparison and
proves their measurements. Preserve the first review, including the maker's qualitative verdict.
For a requested retrospective use a private revision starting here. Preserve earlier locks, reuse valid
captures and keep the new results separate from any scored attempt.

Before a restart, kit upgrade or rubric rewrite, recover the maker's decisions from the entire task
history, including later hands-on comparisons. Preserve them separately from old weights and grader
code. Follow [maker decision controls](calibration.md#maker-decision-controls). Reconcile both sides
of each boundary against the new scoring path before formal validation. Keep diagnostic work moving
while a comparison is open. Report any missing decision explicitly in the handoff.

For T3, also run the [matched maintenance review](maintenance.md#matched-maintenance-review).
The private review helper reads package/task.toml and creates maintenance-review.json alongside
rubric-review.json for T3 tasks. Keep both outside the package.

Before writing each check, [map the outcome and its evidence](checker.md#design-the-outcome-before-the-check).
Trace each material requirement to a player or delivery outcome, nest its observations and controls,
and decide what partial success means. Keep the map in the existing private review. Confirm the
scale and weight after piloting. Revisit gaps and overlaps before lock.

While Stage 3 awaits real input, continue developing and testing individual measurements on available
evidence. Follow [the desktop scheduling rule](checker.md#before-unattended-desktop-tests) even when
the very first menu preflight is pending. Keep the stage open and defer final scoring decisions.

The task's own verifier must penalize visible defects, including small ones. Follow
`checker.md` for coverage and controls. No later visual review supplies missing checks.

When a material outcome lacks evidence, design and run a targeted probe. Improve it until the evidence
settles the question or a specific blocker requires escalation. A list of gaps cannot complete Stage 4.
As each measurement proves useful, implement and exercise its real package check immediately.
Follow the [incremental check procedure](checker.md#build-checks-as-you-go). Keep pilots unweighted.
Do not advance to Stage 5 with missing or untested checks, even if a private comparison looks decisive.
Pilot deterministic measurements and, where visual quality needs judgment, evaluate the
[visual evaluation route](visual-judging.md) before deciding criteria or assigning points. Use three fresh,
independent GPT-6.1 Sol sessions for blind local calibration of proposed model judgments when authorized
and available. Keep solver sessions separate from judges. Local calibration cannot supply formal scores.
For each visual control and scored item, collect exactly three independent Sol readings of identical
evidence. Use the median once. A range above 0.25 or a missing or invalid vote blocks the result for
review. Require the predicted median on controls. Preserve every reading. Never replace a vote.
For Sol pilots and scoring, omit generation-token caps. Use the approved provider default.
Keep the verifier deadline and report timeouts and incomplete responses separately from judgments.
Freeze the prompts, effort and evidence transformation with the grader. See [Sol setup](visual-judging.md#package-and-run).
Review [Faults that stopped our graders](checker.md#faults-that-stopped-our-graders) when writing checks.

**Hard kit limit** — at most 20% of all available positive rubric points may depend on an LLM.
Declare every such ID in tests/grader/sol_items.json. All deductions stay deterministic. Then use
one criterion per independent outcome. **P0 (BLOCK)** if fewer than two items weigh +10 or the rubric or grader
breaks the scale. Describe all five gradient steps in `levels` and award only 0, 0.25, 0.5, 0.75 or 1.
Binary items omit `levels` and award only 0 or 1. Follow the rubric review
in [checker.md](checker.md#stage-4-checks-pass-marks-points) before finalizing and locking checks.

For variable routes, freeze the task-specific rules in Stage 3. In Stage 4 test a second valid route or
implementation as well as a broken one. Reuse saved evidence when it covers both cases.

Read `local-jobs.md` for development. Use the shared machine slots and verified build cache. Put unattended
replays, extraction, measurements and audits in private plans. Enqueue all ready plans with batch_queue.py.
Do independent work, then use wait in this turn, inspect receipts and act on results. On returning check
status first. A pending worker or review flag alone is no reason to end a turn. Before closing stage 4,
review fragile boundaries on repeated controls. Keep
all job files and instrumented builds out of the game and submission. Formal validation still starts clean.

## Stage 5: test it on models, then judge if it is fair

If the maker wants to compare gameplay across returns, use the [local video review](review/guide.md)
after the first review and checker proofs. Count the saved first look once. Use the existing
run by default. Only add trials for an explicitly requested comparison that follows the
launch and reconciliation rules below. Let the maker review the clips before any automated
critique. Keep the review folder outside the task. Resume here to reconcile the results.

Keep the weights locked in stage 4. If a model score exposes a faulty check, follow the correction
and revalidation guidance in [checker.md](checker.md#prove-it). Never tune the rubric to the model's score.

1. Except during the first look, verify the stage 4 rubric review, audit and calibration have passed. Resolve
   any material partial or deferred concern under `checker.md`. For every launch move `C:\tests`, `C:\logs`
   and what is in `C:\workspace\exports` away.
   Inventory private copies before launch. The local runner checks the original, the whole task tree
   (including the sibling game clone, solutions, checker and other trials), its kit, grading folders and
   personal agent homes. Add `--private-root "<folder>"` once per extra copy, including other development
   branches outside these folders. Keep this inventory private. Never add these paths to the solver prompt.
2. From a normal PowerShell window on the PC's own desktop, not as administrator:

   ```powershell
   package\tests\python\python.exe run_model.py --task <task folder> --model gpt-6.2-astra --run astra --hours 12 --game <the maker's game folder>
   ```

   For Opus, use `--model claude-opus-5-5 --run opus`. Each runs in a clean Codex or Claude Code with none of this PC's
   chats or settings, at the `xhigh` thinking level, stops at the time limit and keeps everything in its folder in
   `runs\`. The first time, it asks the maker to sign in to that clean copy.
3. Follow [the contamination review](run-audit.md) after every local run, including the first. Review the
   full trajectory, `run.json` and `contamination.json` before assessing gameplay. Record the conclusion and
   supporting line numbers in the private report. Do not count a run with unresolved material concerns.
4. Put `runs\<run>\built\project` at `C:\workspace\exports\project`, run the full check on it, and move
   `C:\logs\artifacts` to `runs\<run>\artifacts`. Copy the video of its longest window play to `runs\<run>\gameplay.webm`:
   the evaluation specification requires at least 60 seconds of the model's own game being tested.

Score Astra's run from the first look; run it again only if `--status` says so. **A local Opus run is optional and
never a blocker.** Only run Opus locally if Astra scored under 0.70, the task is fair, and the maker explicitly wants
an extra local check using their Claude plan; otherwise note in `report.md` that cloud models will run in SP Lab and
proceed to Stage 6.

| Score | Do this |
|---|---|
| 0 | Something is wrong with the task, the checker or the run. Find out what before anything else |
| Above 0 and under 0.70 | Apply the same evidence review as for every other score |
| 0.70 or more, from any tested model | Only after reconciliation confirms the result, deepen the task or choose another and repeat the affected runs |

The task is ready to pack when Astra scores under 0.70 (and any optional local Opus run also scores under 0.70), with
at least one score above 0. Above about 0.60 is close to the limit: say so in the report. SP Lab runs additional
evaluation models automatically after review.

**Reconcile every run before deciding eligibility, whatever the score.** Use [calibration.md](calibration.md)
to compare every awarded, missed, partial and deducted item to independent play evidence and the maker's
observations. Read the trajectory as for the first look. Keep a single reconciliation record per run.
Resolve both overcredit and undercredit, including missed routes. Never accept a model's
own replay as sufficient proof. Hold acceptance and dependent launches while material discrepancies remain.
Report every run. Never run again just to get a different score.

**What next?** Pack it, then suggest the next best open ideas from `ideas.md`, and ask the maker whether to make another task
from the same game.

## Stage 6: pack it

`package/` is the Harbor format for Windows. Keep its names exactly. Fill in the `task.toml` fields marked `FILL` and
leave the others.

Repeat the developer-view privacy review on the unpacked candidate. Confirm only the intended
instructions and inputs are visible to the developer. Keep private grading files out of those paths.

For judged items include the private Sol adapter, policy, prompts and manifest in `tests/grader/`.
You can assemble and test a private Harbor-format candidate while the live route is being provisioned.
Label its status in the external report. Verify actual calls on the approved route before certifying scores
or declaring this stage complete. Do not ship credentials, a local relay address or the worker service.

Leave out `Binaries`, `Intermediate`, `Saved`, `DerivedDataCache`, `.git`, Python caches and every `PUT-HERE.txt`. Check
that large files are real and not Git LFS pointers. Keep `assets.md` and the `licences` folder in both ends. Remove passwords, keys, personal names and paths from this PC.

Recheck the private calibration record against each final score and the verified checker. Include the outcome
and any demonstrated limitations in the report. Keep reviews outside the solver input and task package.

**Don't test it again if nothing changed.** The full checks in stage 4 were already made from an unzipped copy. Make the final
zip, unzip it somewhere new, and run `grade.py --same-as <the copy that was checked>` in it. If the files are the same, it is
proved. If not, it names them: redo only what `--status` says they touch.

For T3, extend evidence/README.md with the two version identifiers, setup, dates and locations,
normal entry and target level, actions, expected and observed changes and preserved behavior. Link
each outcome to matched records and clean reopen and rebuild logs. Keep the editable starter under
environment/inputs/assets/starter. This kit supplies the completed editable expert project in
solution/project. Link it once. Keep solver action traces separate from gameplay video and expert proof.

The results in `evidence/` must come from the files you send. Put the maker's recording from the first review there too, as
`playthrough.mp4`, along with `evidence/model-gameplay.webm` (at least 60 seconds of a tested model's game being played;
a video of the finished version doesn't count). If the finished version has changed since, ask them to record
`playthrough.mp4` again.

Export the Harbor 1.4 task ZIP for SP Lab using [lab-export.md](lab-export.md) (`python export_lab_package.py package <task-name>-lab.zip --reference <verified reference folder>`).
Keep private model runs, scratch folders and calibration notes outside the uploaded ZIP (retain them locally in the task
folder in case review asks for them).

`report.md` is one page: what the task is, what makes it hard, every build's score, every local model run in a table, whether
the task is fair and why, what the maker said after playing, what isn't checked or rests on the game's own word, faults
you fixed in our tools, and the versions of Unreal, Codex (and Claude Code if used) and Windows.

Show the maker the report and the size of the exported ZIP so **they can upload it directly in the SP Lab UI** (you don't
upload anything yourself unless expressly authorized). After the last task is approved, delete `C:\codex-clean` (and
`C:\claude-clean` if created): they hold their sign-ins.

## What gets tested up front vs. after upload

Separate what must be proved locally before the first upload from what SP Lab checks on intake and during
feedback rounds:

| Stage | What gets tested | Local work required |
|---|---|---|
| **Up front (first upload)** | Evaluation privacy (`--check-text`, `review_numbers.py`), self-contained assets (`--check-assets`), rubric rules (`--check-rubric`), package audit (`audit_package.py`), clean starter baseline (`--baseline`, must be 0), passing reference run (`>= 0.95` / `1.0` with bound `score.json`, `status.json`, `reward.json`, `machine.txt`, `exit.txt`), and quick broken/shortcut controls | Build once, run required local controls and one clean reference grade, then export with `export_lab_package.py`. |
| **In SP Lab (after upload)** | Archive format and static QC, automated AI verifier review (blocking P0 contract/integrity issues vs. P1 review findings and P2 warnings), cold build and starter/reference gates on Lab's baked Windows UE 5.8.4 cloud runner, and downstream model evaluations | None while Lab runs. Do not duplicate Lab's full cold-runner execution locally unless a specific local reproduction is needed. |
| **On Lab feedback (same-major repair)** | Fixing reported grader, reader, rubric or play issues without breaking passing items | Read the full feedback list first and ask `grade.py --status` what changed. Iterate on check/reader fixes with `grade.py --rescore <folder> --only <IDs>`, then one full `--rescore <folder>`. Test any timing or route tweak with a 15–30 s short probe before running `grade.py --update <folder>` on only the changed play(s). Reserve a full local reference rerun for when the game itself changes, the packaged runtime changes materially, or a fresh receipt is required; never edit or fabricate a prior receipt after a run. |

## When we send feedback

We run more models, and a person reviews every task. The maker may get a list of things to change, and is paid once the
task is approved. Put our list in `feedback.md`, go through all of it before changing anything, and ask `--status` what
each change means. Then change it all at once, reuse saved plays (`--rescore --only`, `--rescore`, or `--update`) so you
redo only what is needed, raise `task_version` in `task.toml`, say in the report what changed for each point, and pack it again.

## Working with the maker

- They choose the task, play the finished version if you built it, read the instructions, play Astra's version, send the
  first review, and draw the line where a pass mark is a matter of taste. Do the rest without them. They can type or
  dictate.
- When you need them, start with **"Waiting on you:"**. Otherwise start with **"Nothing needed from you"** and say what is
  running. Plain words, one question at a time.
- **Keep the desktop free by default.** Run probes locally. Use headless replays for rules and
  `offscreen_probe.py` for rendered probes and ladder clips as described in `checker.md`. No cloud account needed.
  Never silently switch a background probe to desktop input. Batch necessary real-input checks and hands-on
  comparisons into agreed desktop sessions. Tell the maker when the desktop is free again.
- **Nobody may use the PC during a real-input window play.** Tell them before you start one. Run the short
  [desktop preflight](checker.md#before-unattended-desktop-tests) on **both the reference and
  the submitted build** before unattended window plays. Keep each verified launch path fixed
  across sessions and retries. Give each attempt its own evidence folder. A changed path or
  build needs a new preflight.
- For an explicit live focus-loss requirement use the dedicated experimental `focus_loss` action
  in [checker.md](checker.md#test-automatic-pause-on-focus-loss). Pilot it in an authorized desktop
  slot before relying on it. Keep normal guards and background replay behavior unchanged.
- **A popup interrupts a play, not the whole task.** Let the runner retry, then follow the desktop recovery steps
  in `checker.md`. Keep doing independent work, recheck the desktop after each batch and resume missing trials
  as soon as it clears. Never score an interruption or send blind clicks or keys to dismiss a window.
- Never guess how long something will take. Time it, or say you don't know.
- If something unexpected comes up, take the fairer choice, write it down and carry on. Defer spending they
  haven't agreed to, opening lock 1 or 2, irreversible actions and work prevented by a broken PC.
  Respect required review gates. Pause for the maker only when no authorised independent work can advance.
