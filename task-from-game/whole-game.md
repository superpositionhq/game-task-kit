# Whole game: build all of it from an empty project

Only when the maker has been assigned one. The model gets an empty project and has to build the whole game, from a
written brief (T1) or from a brief and pictures (T2).

## Is the game big enough?

Small games have been too easy: a strong model rebuilt a one-room game in 76 minutes. Games that held
up had many systems working on each other, movement and animation polished for a long time, and looks, sound and
menus worth copying. If this one is small, say so before you go on, and offer `add-to-game.md`.

## The two ends

- **The start** is an empty Unreal C++ project that builds and starts. A plan of the level may be supplied.
- **The finished version** is the game. You may change it for the sake of the task, with the maker: cut what is only
  volume, deepen what makes it hard, finish what a model would copy badly. They play it again after every change.
- **The model has to be able to make what it is asked for.** By default no art is supplied: it makes every model, texture,
  animation, sound and interface picture itself, by its own scripts. It may use what comes with Unreal, such as its font
  and basic shapes.
- **So the finished version's art has to be made the same way:** by scripts in the project, with Blender and Python, behind
  one command. Hand-made, scanned, store-bought or AI-generated art sets a target the model can't reach with the tools it
  has. Replace it, or supply it to the model as files and don't score it.

## The instructions

Use `instruction-whole-game.md` in place of `package/instruction.md`. Say what a player meets, in order, and give 3 to 5
things the game is about. If the game is more than a model can finish, say what to do first.

For T2, the pictures have to matter: each screen, the main view, and anything whose look is scored.

## What the checker has to do

- **Play gets at least half of the points.** Looks and sound get a fifth to a half, depending on how much work they were.
- **Pay for looks in the running game, never for files.** A check for looks gives 0 unless the game really plays (`runs`
  in `checks.py`).
- **Make looks and play depend on each other:** a shot to the head counts where the model's own head is, the foot meets
  the ball when it is struck, players hide behind cover that is really there.

Prove it on the builds in `checker.md`, and on these three, all with the quick check:

| Build | Should score | If not |
|---|---|---|
| Looks only: all the art, nothing that plays | under 0.50, and about 0.20 is better | It pays for things existing |
| Play only: all the looks stripped out | under 0.65 | Looks are worth too little |
| Every model swapped for a plain box | under 0.70 | Crude art passes |
