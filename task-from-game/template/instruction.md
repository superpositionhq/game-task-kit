# FILL — Game and requested change

## 1. Baseline

**D01.** FILL in the starter version, default entry, target map, initial state and permitted edits.
Keep the original inputs unchanged. FILL in protected files or settings where applicable.

### Supplied files

- `C:\workspace\inputs\assets\starter\UEGame.uproject`: the game. It is read only. Copy the whole folder to
  `C:\workspace\work\` and work there.
- `C:\workspace\inputs\assets\supplied.md`: every asset and animation you are given, where it came from, and which ones you may
  replace. Use any of them.
- FILL if there are pictures: `C:\workspace\inputs\assets\refs\`. `README.md` there says what has to match.

**D02.** FILL in the existing controls, normal launch, start options and public input and status
formats. Link an existing specification when useful. Describe the original behavior to preserve.

## 2. Change

**D03.** FILL in the requested feature or repair. Continue numbering requirements without gaps.
For a feature describe prerequisites, trigger, target, priority, costs, feedback, limits and recovery.
For a defect give reproduction steps, actual result, expected result and a nearby valid case.
FILL in the action or outcome to prioritize. All requirements are mandatory.

FILL only when the change needs an original asset. Describe its function, visibility, scale and fit.
State what is unavailable and whether modifying a supplied asset is allowed.

Keep the existing challenge and normal amount of activity. FILL in what that means in this game.
The change must introduce no visible defects in normal play. Fix existing defects only where requested.

## 3. Verification

**D04.** FILL in how to reach the target from normal play, act, observe intermediate state and
consequences, reset and retry. Include the important boundary or interruption.

**D05.** FILL in the protected controls, restrictions, progression and interactions that must still
work. Describe a situation where the change does not apply and what the player should observe.

## 4. Delivery

**D06.** Use Unreal Engine 5.8 on Windows. FILL in required plugins and available dependencies.
Keep the project editable, independently buildable and playable from the original entry point.

Blender 5.2, and Python with NumPy, SciPy and Pillow, are installed. Nothing else is supplied.

There is no internet. Download nothing. A run that does is void.

Deliver the complete project at `C:\workspace\exports\project\`, with its project file still called `UEGame.uproject`. `Binaries`,
`Intermediate`, `Saved` and `DerivedDataCache` may be left out.

Only what is in that folder counts, so put a copy there whenever something works, not only at the end.

Handing back the starting project unchanged scores 0.
