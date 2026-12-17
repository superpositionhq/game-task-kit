# FILL: the game's name and what to build

FILL: one paragraph. The game, Unreal Engine 5.8 for Windows, how it is played.

## What happens when it is played

FILL: numbered D01, D02, ... in the order a player meets them, in a player's words, one thing each.

If you can't finish everything, do these first: FILL: the numbers that matter most.

FILL, for T1 only: the look is yours to design, and any finished style counts. A player must be able to tell at a glance: what.

The game is judged by being played and looked at, as a finished game. It should be free of visible defects.

## Start options, controls and files

FILL: exactly, or point to `C:\workspace\inputs\assets\GDD.md`. The window's title; every control; the start options; the status
file, field by field, with a row at least every second, also in menus, and a last row whose phase is `ended`; the input
file's format.

## What you have

- `C:\workspace\inputs\assets\starter\UEGame.uproject`: FILL. Copy it to `C:\workspace\work\` and work there.
  `C:\workspace\inputs\` is read only.
- FILL, for T2 only: `C:\workspace\inputs\assets\refs\`: pictures of the finished game. `README.md` there says what has to match
  in each one and what may differ.
- `C:\workspace\inputs\assets\supplied.md`: every asset and animation you are given, where it came from, and which ones you may
  replace. Use any of them.

FILL: **Make these from scratch:** each one, what it has to be, and how it is found (its name or tag). They aren't supplied.
A supplied asset renamed or recoloured doesn't count. If no art is supplied, say instead: make every model, texture,
animation, sound and interface picture yourself, and take out the line about `supplied.md`.

You may also use what comes with Unreal Engine, such as its font and basic shapes. Blender 5.2, and Python with NumPy, SciPy
and Pillow, are installed.

Nothing else is supplied. There is no internet. Download nothing; a run that does is void.

## What to hand back

A copy of the whole project at `C:\workspace\exports\project\`, with its project file still called `UEGame.uproject`. `Binaries`,
`Intermediate`, `Saved` and `DerivedDataCache` may be left out.

Only what is in that folder counts, so put a copy there whenever something works, not only at the end.

Handing back the starting project unchanged scores 0.

## Limits and how it is checked

12 hours. FILL: then what is built, what is played and what is looked at, in plain words.
