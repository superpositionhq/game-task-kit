# FILL: the game, and the change in a few words

## The game as it is

FILL: one paragraph. The game, Unreal Engine 5.8 for Windows, how it is played, and how to start it.

These work today and have to keep working:

- **D01.** FILL: three to five things, one line each, numbered D01, D02, ...

## What to change

FILL for a bug or an art fault: how to make it happen step by step, what is wrong, and what should happen instead.
FILL for a feature: what it does, what it costs the player, what they see, and how it is undone or left.

- **D04.** FILL: carry on the numbering, one thing each, as a player sees it.

All requirements are mandatory. Prioritise FILL. This sets the order of work without reducing the scope.

The change must introduce no visible defects during normal play, including menus and animation transitions.
Existing visual defects only need fixing where requested.

How you do it is up to you. The normal amount of everything has to stay: FILL, such as "the same number of vehicles and
the same pace of play".

FILL: each file or setting that must not be changed, if there are any, in its own paragraph.

## Start options, controls and files

FILL: exactly, or point to `C:\workspace\inputs\assets\GDD.md`. The window's title, the controls, the start options, the
status file field by field, and the input file's format. The project already has all of these. They have to keep working.

## What you have

- `C:\workspace\inputs\assets\starter\UEGame.uproject`: the game. It is read only. Copy the whole folder to
  `C:\workspace\work\` and work there.
- `C:\workspace\inputs\assets\supplied.md`: every asset and animation you are given, where it came from, and which ones you may
  replace. Use any of them.
- FILL if there are pictures: `C:\workspace\inputs\assets\refs\`. `README.md` there says what has to match.

FILL if there is a new asset to make: **Make this from scratch:** what it is, how big it is in the game, what it has to do,
and how it is found (its name or tag). It isn't supplied. A supplied asset renamed or recoloured doesn't count.

Blender 5.2, and Python with NumPy, SciPy and Pillow, are installed. Nothing else is supplied.

There is no internet. Download nothing; a run that does is void.

## What to hand back

A copy of the whole project at `C:\workspace\exports\project\`, with its project file still called `UEGame.uproject`. `Binaries`,
`Intermediate`, `Saved` and `DerivedDataCache` may be left out.

Only what is in that folder counts, so put a copy there whenever something works, not only at the end.

Handing back the starting project unchanged scores 0.

## How the game is checked

FILL: what is built, what is played and what is looked at, in plain words: the change, and the rest
of the game.
