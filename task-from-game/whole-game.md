# Whole game: build all of it from an empty project

Only when the maker has been assigned one. The model gets an empty project and has to build the whole game, from a
written design (T1) or from a design and pictures (T2). If they haven't said which, "from text" is T1 and "from images" is
T2; ask only if you can't tell.

**All the stages in `SKILL.md` hold.** These are different:

| In `SKILL.md` | For a whole game |
|---|---|
| Suggest ideas and choose one | There is nothing to choose: the game is the task. Skip `ideas.md` |
| The start and the finished version | The start is an empty project, and the finished version is the game |
| What the checker needs goes into both ends | Only into the finished version. The start stays empty. The design says exactly what the model has to build for it: the start options, the status file, the input file and the cameras |
| "Is Astra's version as good as the finished one?" | As good **a game**: as complete, as good to play and as well finished. In a T1 it may look nothing like theirs |
| The untouched start, in full | The same, and it has to earn 0. Let a play give up early if no game ever starts, or this takes longer than any other check |
| The one more build | The three at the end of this file |

## Is the game big enough?

Small games have been too easy: a strong model rebuilt a one-room game in 76 minutes. Games that held
up had many systems working on each other, movement and animation polished for a long time, and looks, sound and
menus worth copying. If this one is small, say so before you go on, and offer `add-to-game.md`.

## The two ends

- **The start** is an empty Unreal C++ project that builds and starts. A plan of the level may be supplied.
- **The finished version** is the game. You may change it for the sake of the task, with the maker: cut what is only
  volume, deepen what makes it hard, finish what a model would copy badly. They play it again after every change.
- **The model works offline, so it can only use what you supply or what it makes.** For each asset in the finished
  version, choose one:
  - **Supply it.** Existing assets and animations are fine if `asset-rules.md` allows them. Put the files in
    `environment/inputs/assets/` and list them in `supplied.md`. Don't score how a supplied asset looks, only how it is
    used in the game.
  - **Ask the model to make it from scratch.** Then the one in the finished version is made the same way: by a script in
    the project, with Blender and Python. Art that is hand-made, scanned, bought or AI-generated sets a target the model
    can't reach with the tools it has.
- **Ask for at least one asset from scratch that matters in play,** such as the main character, a weapon or the ball. It
  makes the task harder. Asking for all of them is fine too.

## The instructions

Use `instruction-whole-game.md` in place of `package/instruction.md`. Say what a player meets, in order, and give 3 to 5
things the game is about. If the game is more than a model can finish, say what to do first.

**The design goes in `environment/inputs/assets/GDD.md`,** whole and checked against the finished version. For each thing the
game does, give what starts it, what it needs first, what changes, what the player sees and hears, what it costs, the
exceptions, and how to recover. Cover the controls, every screen, how a round is won, lost and started again. Rules of the
game keep their numbers. Waiting, or holding one key, must not win.

**T1, text only:**

- No pictures, anywhere. Delete `refs/` and the line about it, and don't mention a picture or "like ours" in the text.
- **The look is the model's to design.** Say what a player must be able to tell at a glance (which man is his, where the
  ground ends, which door is open) and that any finished style counts. Give names, sizes and words only where the rules, the
  controls or the checker need them.
- No check compares with our game: not its colours, style, layout or timing. Try every check about looks on a second style
  of the finished version, by swapping materials and light. It keeps all its points.
- In `task.toml`: `development_type = "T1"`, `requirement_form = "detailed"`, `vl_dependency = "否"`.

**T2, pictures:** they have to matter: each screen, the main view, and anything whose look is scored. The text gives what a
picture can't show, such as controls, timing and rules. In `task.toml`: `"T2"`, `"detailed"` and `"是"`.

## What the checker has to do

- **Play gets at least half of the points.** Looks and sound get a fifth to a half, depending on how much work they were.
- **Pay for looks in the running game, never for files.** Take every picture for a check about looks during a play with
  normal input, at the moment it is about. If the game never gets there, there is no picture and that item earns nothing.
  Don't make it depend on whether another item was met.
- **Pay for animation only when the body that is seen is the one moving.** A hidden skeleton can move inside a box.
- **Make looks and play depend on each other:** a shot to the head counts where the model's own head is, the foot meets
  the ball when it is struck, players hide behind cover that is really there.

For a whole game, do all three of these in place of the one more build in `checker.md`, with the quick check:

| Build | Should score | If not |
|---|---|---|
| Looks only: all the art, nothing that plays | under 0.50, and about 0.20 is better | It pays for things existing |
| Play only: all the looks stripped out | under 0.65 | Looks are worth too little |
| Every model swapped for a plain box | under 0.70 | Crude art passes |
