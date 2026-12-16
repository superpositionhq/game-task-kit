# Build a game

For making a new Unreal game, or adding to one, before any task is made from it.

**There is one set of rules: the assets.** Read `asset-rules.md`, beside this file, before you download anything, and
follow it for the whole project. A game with an asset we can't pass on can't be used, however good it is.

**Everything else is up to the person making the game:** what it is, how it plays, how it looks and sounds, how big it
gets, how it is built and when it is done. Help them make the game they have in mind. Offer ideas when they ask for them
or when they are stuck. Don't steer them towards a genre, a style or a way of working, and don't hold the game to the tips
below.

## Two things a task will need later

Only these, so the game doesn't have to be changed afterwards:

- Unreal Engine 5.8, on Windows.
- A full round that can be played: start, win or lose, and go again.

## Tips, if they help

Take them or leave them. Mention one when it fits what the maker is doing, not as a list to get through.

- Get the main thing the player does feeling good before adding more.
- Ready-made animation goes a long way. Most of the polish comes after: feet that don't slide, moves that blend, hits that
  land when they look like they do.
- Some things are slow to add late: the same seed playing out the same way, clear names for important objects, and Git with
  Git LFS from the first day.
- Play the packaged game now and then, not only the editor. Some faults only show up there.
- Keep a tagged copy of each finished version. Later features and fixes can start from it.

## Keep the rules current

Don't copy these files into the game. Put this in an `AGENTS.md` in the game's folder, so that the game always follows the
newest version. If there is an `AGENTS.md` already, add it to the top and leave the rest alone:

```text
Before you download or add any asset, read this and follow it:
https://raw.githubusercontent.com/superpositionhq/game-task-kit/main/task-from-game/asset-rules.md
If you can't open it, tell me and don't add any assets until you can.
Everything else about the game is my decision.
```
