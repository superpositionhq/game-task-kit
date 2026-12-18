# Maintenance: change a working game without breaking it

The model gets a working, playable game and has to add a feature, fix a bug or repair its art. What makes this hard is the rest of the
game: the obvious change breaks something else.

**An example.** Vehicles in a strategy game drive through each other. Make them collide properly. The easy answers all
fail: traffic jams at the bridges, harvesters that never reach the refinery, or so few vehicles that nothing ever meets.
It was seven scored items, and it was hard.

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
shortcut a weak model would take, and how you would check it. They choose. If none is good, read `add-to-game.md`: one
weak task is worse than none.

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
- **The finished version is one the maker is proud of.** Build or improve it with them: they play, say what is wrong, you
  fix.
- Both ends differ only in the task. Take every other fix to both.

**Too easy?** Deepen it before you look for another. Add something the change has to live with: more units at once, a
second place where it has to work, saving and loading it, the computer players using it too. Change what a player has to
weigh up. More of the same thing is only more work. Never make the text vaguer.

## An asset made from scratch

**A feature asks for at least one new asset** that the model makes itself: a model, an animation, a sound or an effect. It
makes the task harder, because the model has to make something good and then get it working in the game.

**Supply everything it needs except that asset.** For example, the game comes with its characters, animations and scenery,
and the task is to add a grappling hook: the model makes the hook, and uses the rest as it is.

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

## The instructions

Four parts. Number the requirements D01, D02 and so on, straight through all four:

1. **The game as it is.** What it is, how to start it, and three to five things that work today and have to keep working.
2. **The change.** For a bug or an art fault: exactly how to make it happen, what is wrong, and what should happen instead. For a feature:
   what it does, what it costs, what the player sees, and how to undo or leave it.
3. **What has to survive.** The situations that will be played again. If a file or a setting must not be touched, name it.
4. **What to hand back.** The whole project, how it is started, and that the work is done on a copy.

Say how it will be checked, and that the normal amount of everything has to be there: emptying the road is not a fix.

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
