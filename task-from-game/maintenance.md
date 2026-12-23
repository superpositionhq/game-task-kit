# Maintenance: change a working game without breaking it

The model gets a working, playable game and has to add a feature, fix a bug or repair its art. What makes this hard is the rest of the
game: the obvious change breaks something else.

**An example.** Vehicles in a strategy game drive through each other. Make them collide properly. The easy answers all
fail: traffic jams at the bridges, harvesters that never reach the refinery, or so few vehicles that nothing ever meets.
It was seven scored items, and it was hard.

## Readiness before extraction

Start with the maker's current goal, existing task notes, play evidence and actual project history.
For a check-in, work read-only. No setup, new gameplay, tags, builds, trials or lock is needed to
offer a preliminary assessment. Reuse clean builds already underway. Preserve unrelated work and
earlier tasks. If an endpoint cannot be verified yet, say exactly what is unproven.

Identify the smallest coherent player-facing change worth assigning. Compare the full feature with
a narrower version when the branch spans multiple systems. A larger scope is appropriate when the
parts jointly deliver one experience. Avoid assembling unrelated work or splitting by commit count.
Record the candidate baseline and finished snapshots, including uncommitted or external assets that
matter. Check that the change can be isolated without removing the systems that make it meaningful.

Answer five questions using observed facts, with a concrete uncertainty wherever evidence is thin.

1. Is the before version a playable, editable game with the required entry and protected behavior?
2. Is there a genuine new behavior or reproducible defect with one primary focus? What can a player
   do or observe afterwards that they couldn't before? For a repair, what valid behavior must survive?
3. What makes this substantive? Identify a credible shortcut, the dependency or difficult boundary it
   misses, and the play that exposes it. Visual and structural repairs can supply that challenge.
4. Can an independent solver complete the change offline with the supplied assets, tools and time?
   Account for clean build time, asset permissions, setup, available space and test time.
5. Can the grader reproduce the difference, observe intermediate state and distinguish a valid
   alternative and a regression? Name a short matched play and an unaffected control.

Give one decision and its evidence. Distinguish suitability from a proven difficulty score.

- **Ready to extract** — proceed within the requested scope. Validate both endpoints before lock.
- **Promising, evidence missing** — identify the smallest check that would settle it. If extraction
  is authorized, run available checks, preserve results and reassess. Don't inflate the task.
- **Too broad** — propose a coherent boundary with a playable starting state and reassess it.
- **Not enough yet** — stop extraction. Explain the actual shortfall, the smallest natural improvement
  or next milestone, and what would warrant another look. Do not invent a defect, force an asset,
  silently build extra gameplay or start a solver. Revisit only when evidence or scope changes.

No line count, commit count, number of systems or new asset establishes readiness. Keep any assessment
in existing private notes. Respect a requested check-in even if other modes normally proceed automatically.

## Find it in how the game was made

Look in the Codex sessions for this game's folder (`%USERPROFILE%\.codex\sessions`) and the git history, play the game,
and ask the maker: "What took the most goes to get right?" and "What would you still like to fix or add?" Best first:

1. The maker said it was still wrong after the AI said it was fixed, twice or more.
2. It was fixed, then broke again when something else changed.
3. The cause was somewhere else: it looked like animation and was physics.
4. It only shows in play: over time, at speed, with a lot happening, after a restart, in a second place.

**Art faults count too:** parts that cut through each other, gaps, cracks or broken faces, a limb that collapses or
stretches when it bends, a skeleton that moves the wrong part, or a pop between two animations. See "Art repairs" below.

Don't count rounds where the maker only changed their mind. Turn down menus and text, more of the same content, setup
trouble, one-place fixes that are obvious from the code, and anything that can be solved without running the game. A new
feature that sits beside the others without touching them is usually too easy.

Show the maker **at most three**, best first. For each: what a player sees, what makes it hard and the evidence, the
shortcut a weak model would take, and how you would check it. They choose. If none is good, report the shortfall. Use `add-to-game.md` only when further development is requested.

## Make the two ends

You may edit the game for the sake of the task. Either end can move:

| | The start can be | The finished version can be |
|---|---|---|
| **A bug** | the game from before it was fixed, or the game with that bug brought back | the game as it is now, or with a better fix |
| **A feature** | the game from before it was added, the game with it properly taken out, or the game as it is now | the game as it is now, or with the feature built now |

- **The start is a good game in its own right.** It builds, has a full loop, and everything but the task works.
- **A bug has to be real:** one this game had, or one it would get from ordinary development. Never plant a fault just to
  trip up a model, and never hide it. Say in `task.toml` how it came about, honestly.
- **Nothing in the start gives the answer away:** no leftover code, settings, names, comments or history.
- **Push the finished version well beyond "barely works".** Build and polish it with the maker—using extra model passes
  and hands-on review—until its feel, animation, visual clarity, audio, collision and edge-case handling are unmistakably
  strong, strictly within what `instruction.md` requests. A wide, honest quality lead over a one-shot model gives the
  verifier more fair, observable ways to penalize sloppy attempts without weakening checks for a rough reference or
  overfitting to unpublished details.
- Both ends differ only in the task. Take every other fix to both.

**Too easy?** Stop and reassess. If further development is requested, consider deepening it. Add something the change has to live with: more units at once, a
second place where it has to work, saving and loading it, the computer players using it too. Change what a player has to
weigh up. More of the same thing is only more work. Never make the text vaguer.

## An asset made from scratch

Prefer meaningful original asset work when it belongs to the feature. A systems, integration or
repair task can be substantial using only existing assets. Do not require an unrelated prop. Where
the task needs a new asset, supply the dependencies and leave its creation to the solver.

- **The feature has to need it,** and a player sees or hears it doing its job: a bridge that units cross, a tackle that
  meets the ball. Something placed beside the game doesn't count.
- **The model can make it with what it has:** Unreal, Blender, and Python, with no internet. So the one in the finished
  version is made that way too, by a script in the project, not downloaded or made by an AI art service.
- **Say what it has to be, not how to make it:** what it is, how big it is in the game, what it has to do, and that it
  fits the look of the rest. Say that it isn't supplied, and that a supplied asset renamed or recoloured doesn't count.

**A bug fix or an art repair only asks for one if the fix really needs it.** Don't add one just to make it harder.

## Art repairs

A repair to the shape of a model, or to how a character bends and moves. Everything above about bugs holds: it is a real
fault, seen in play. What makes it hard is that the quick fix spoils something else: moving a part opens a gap, shrinking
it changes the outline, and new weights on an elbow break every other animation that uses the skeleton.

- **Check first that it can be done** with Blender and Unreal, with no internet. The finished version is repaired that way.
- **Say what is wrong and where to see it,** not which bone, part or file causes it.
- **Choose one kind:** the shape and fit of parts, how a body bends, or how things move and block each other.

Check all of these, in the running game:

- **The fault is gone,** from several sides and through the whole movement, not only in the pose or view where it was
  reported. If the model has simpler versions for a distance, check those too.
- **Nothing was lost to get there.** Parts that should touch still touch, the outline and the size are the same, nothing is
  hidden or missing, and there are no new gaps, stretching or flicker.
- **It still works in the game.** It moves as far as before, keeps its timing, and blocks and lets through what it did.
- **Whatever shares it is still right:** other animations on the same skeleton, and things held or attached.

Play the start and the finished version with the same level, action and cameras, and measure the difference. Add fixed
cameras on the fault to both.

For structural repairs compare seams, normals, silhouette, intended contact, collision and travel
through motion and applicable LOD changes. For rigging inspect reference pose, joint axes, weight
influences, shape through extreme bends and twists, blends and return to rest. Retest shared sockets,
attachments and Animation Blueprints after reopening. Score defect removal under requirements, distinct
motion or silhouette quality under presentation and compatibility under engineering. Count each once.

## The instructions

Use development_type = "T3", requirement_form = "not_applicable" and vl_dependency = "否".
Number the public requirements from D01 continuously. Use one primary focus.

**No reference images in T3 solver inputs.** This includes optional examples, mood boards,
screenshots, renders, crops and frames from the finished solution. Do not embed, link or supply
them in the brief, supporting files, starter, resource packs or archives. Describe visual goals
in words and assess them in play against the written change and the starter's style. Never score
similarity to a private picture. Keep the finished project and review evidence private.

Run `grade.py --check-assets` before the first attempt and before delivery. It flags the standard
reference folders, loose pictures at the root of inputs or assets, image embeds in public instructions and inconsistent metadata. Inspect the
remaining files and links manually, including nested archives and asset previews. Keep legitimate
game assets such as textures, sprites and UI icons. For an existing draft, move references out
of public inputs, remove their mentions and refresh the asset inventory and instruction review.

Distinguish the following four sections.

Keep the four sections developer-facing. In Verification, give normal gameplay steps and the
expected player experience. Exclude the private test plan, scoring consequences and checker logic.
For example, “Preserve the existing controls, combat tuning and balance unless the requested change
requires otherwise.” Name exceptions and new controls. A reference to the editable starter can
define exact values without repeating them. Spell out any changed settings.

1. **Baseline.** Name the version, read-only starter, working copy, map, initial state, normal controls,
   allowed edits and protected behavior. Identify the reported defect and its impact when applicable.
2. **Change.** Describe the trigger, target, prerequisites, costs, feedback, limits and recovery.
   Where actions compete, specify which takes precedence in play. For a repair give reproduction
   steps, actual and expected results and a nearby valid case.
3. **Verification.** Explain how to reach the situation, act, observe results, reset and retry. State
   the existing behavior, restrictions and challenge that must survive. Avoid private detector details.
4. **Delivery.** Specify the engine family, platform, required plugins, offline dependencies and
   complete editable export. Keep the original entry point. No separate new GDD is required.

## Matched maintenance review

In Stage 3, compare the starter, completed project and later the attempt from equivalent states.
Keep seed, level, inputs, camera and settings comparable. Use corresponding actions if timing differs.
For each change observe the initial condition, trigger, intermediate state, affected target, visible result
and a downstream action that consumes it. Check the feature-off state, repetition, interruption and
retry where relevant. For fixes repeat the original fault and a nearby valid action. Include a control
that delivers the change but damages protected behavior. Detect inherited faults separately.

Select only relevant integration checks. For shared resources, trace ownership and simultaneous events.
For navigation, change a route or target. For events and callbacks, remove, reuse or cancel an object
and check for stale side effects. Check Blueprint and C++ calls, referenced assets, map loading,
effective defaults and instance overrides where affected. Test real process restarts and old saves
only when relevant. Reopen both editable copies and clean-build without local caches. Verify default
entry and affected level, recovery, stability and logs. Match hardware, settings, workload and sampling
when checking stated performance targets. Never invent a threshold or require one implementation.

During Stage 4 run `python review_rubric.py --task <task folder> --draft`. In the private
maintenance-review.json choose kind feature, bugfix, mesh_repair or rig_repair. Record one focus,
exact versions or source manifest hashes including assets, matched setup, edit boundaries and protected
behaviors. Fill the integration, boundary, recovery, clean rebuild and evidence fields with results
or precise evidence references. Explain any inapplicable subcase. Set decision to verified only after
inspection. Refresh the draft after setting the scope and before signing off individual rows.

For every rubric-review.json row record starter_observation, reference_observation and contrast_control.
Use the same stimulus for both observations. Cite the near miss or independently broken control.
For each positive row show the added value beyond the starter. For each negative row identify the
formerly working behavior and demonstrate a regression. A missing change loses change credit only.
Keep the kit's zero starter rule and deterministic deductions. Do not turn an inherited defect or
an unobservable event into a deduction. Record an unresolved visual regression in the audit when a
reliable allowed check is missing. Reconcile the attempt separately during Stage 5.

Run the review again without --draft and the normal calibration check. The helper checks record
structure and flags changed inputs. It cannot establish that gameplay occurred or that all assets
match a commit. Verify source manifests and inspect the evidence. Keep these records private.

## What the checker has to do

Use three examples when available. Compare the start, approved change and attempt in the same situation.
Record the improvement the player experiences, a plausible cosmetic shortcut and what must still work.
In the calibration record separate a missing change from a new regression and an inherited defect.
Do not charge the model for inheriting a fault it was never asked to fix. Reuse the original baseline
for unchanged systems only if it is the same version and setup.

Compare corresponding gameplay views with the start. A requested visual repair that still fails loses
repair credit. A new visible fault in a previously working behavior incurs a regression deduction.
Apply this even to small faults. Count each fault once, including when several views reveal it.

- **Score the change and the rest of the game separately.** All the points are for the change. What already worked earns
  nothing, and breaking it is a deduction, one for each thing.
- **Check the shortcut first.** Count what should be there (units, matches, income, pace) before you read whether the
  change worked. If too little happened, the change wasn't shown.
- **Play the start the same way** and keep the numbers: they say what "as before" means.

The one more build for the table in `checker.md`, the first of these that fits:

- **An art repair:** the part hidden, or shrunk until nothing touches. It scores low.
- **A new asset:** the finished version with that asset swapped for a plain box, or for a supplied one. It loses the asset's
  points.
- **Anything else:** the change done right with one other thing broken. It loses those points and no others.
