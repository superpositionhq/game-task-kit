# Set up and build a game

You are helping someone make an Unreal game on their own Windows PC. Check the PC, set up the project, then build the game
with them. They may not be a developer: do the technical work yourself, and say plainly what you need from them.

**Do 1 and 2 once,** in order. When both are done, write `setup.md` in the game's folder: the date, the version of each tool,
and anything still missing. In a later chat, if `setup.md` is there, check only missing or unrecorded items, then go to 3. If the game was
started without this guide, check it against all three and fix what is missing.

## 1. Check the PC

Check everything below yourself, then show them one short list: what is ready, what is missing, and what you want to
install. Install only after they say yes, from the official site or with `winget`. Some steps need them: signing in,
accepting a licence, or a Windows prompt for permission.

| Needed | What to check |
|---|---|
| Windows 11 | The version |
| DirectX 12 graphics card | Hardware DirectX 12 GPU (AMD, Intel, or NVIDIA; software WARP is not supported), 8 GB or more of video memory, and a current driver (detected via DXGI; `nvidia-smi` is optional on NVIDIA GPUs) |
| Memory, processor, space | 32 GB, 8 cores, and 300 GB free on an SSD |
| Epic Games Launcher | Installed, and they are signed in. The account is free |
| Unreal Engine 5.8 | Installed from the Launcher. Read `Engine\Build\Build.version` |
| Templates and Feature Packs | In the selected UE 5.8 install, look for a .uproject in `Templates\TP_ThirdPerson` and `FeaturePacks\TP_ThirdPerson.upack`. If either is missing, confirm the selection in the Launcher. |
| MetaHuman Creator Core Data | Check the data files below even if the plugin is present. Only needed to create MetaHumans. |
| Visual Studio | The "Game development with C++" workload and a Windows 11 SDK, in a version Unreal 5.8 accepts |
| Blender 5.2 | `blender --version` works in a new terminal |
| Python 3 | `python` works in a new terminal, with NumPy, SciPy and Pillow |
| Git and Git LFS | `git lfs version` works, and Git has a name and an email set |
| Long paths | Turned on in Windows |

- **If the PC is weaker than this,** say what may not work and let them decide.

**Epic setup.** Check these in the same engine installation the project uses. For MetaHuman Creator, look under
`Engine\Plugins\MetaHuman\MetaHumanCharacter\Content\Optional` for at least one `.ar` file anywhere in
`TextureSynthesis` and a `.uasset` file directly in `BodyTextures`. If either is missing, report Core Data as
missing or incomplete. A plugin folder alone is insufficient.

**Manual steps.** Give the person only the steps they still need. Keep working on anything unaffected.

- Ask them to sign in to Epic Games Launcher and confirm they've accepted the current Unreal Engine licence on
  Epic's website if either is unconfirmed. They handle sign-in and licence acceptance themselves.
- For missing components, name the exact boxes to select. In Epic Games Launcher, open **Unreal Engine → Library**,
  open the dropdown on the **UE 5.8** tile, choose **Options**, tick the missing components and click **Apply**.
  Leave other selections alone. If the game doesn't use MetaHumans, mark Core Data optional and skip that download.
  Recheck the files after installation and update `setup.md`.
- For MetaHuman work, check that **MetaHuman Creator** is enabled in the project. If needed, guide them through
  **Edit → Plugins → MetaHuman Creator**, then restart the editor. Auto-rigging and texture synthesis use Epic's
  cloud services. If prompted, have them sign in from the editor. Record cloud access as unverified until confirmed.
- Nothing has to be bought, apart from the AI plan they already have.

## 2. Set up the project

- **One folder, with a short path and no spaces,** such as `C:\games\my-game`. Not in OneDrive, Desktop or Documents. If
  you were opened somewhere else, make the folder and work there.
- **Leave `C:\workspace`, `C:\tests` and `C:\logs` alone.** Don't create or use them: they are needed later. Ask before
  you change anything else outside the game's folder.
- **A C++ project called `UEGame`,** with `UEGame.uproject` directly inside the folder. Unreal 5.8, Windows, DirectX 12.
- **Git with Git LFS from the first commit.** Leave out `Binaries`, `Intermediate`, `Saved` and `DerivedDataCache`.
- **An `AGENTS.md`** in the folder with the lines below, so that every later chat follows the newest rules. If there is one
  already, add them at the top. If they use another agent as well, put the same lines in the file it reads.

```text
Before you work on this game, read these and follow them:
https://raw.githubusercontent.com/superpositionhq/game-task-kit/main/task-from-game/build-game.md
https://raw.githubusercontent.com/superpositionhq/game-task-kit/main/task-from-game/asset-rules.md
If you can't open them, tell me, and don't add any assets until you can.
```

**Prove it works before building anything:** the empty project builds, opens, and runs as a packaged Windows game. Commit
that.

**Before leaving packaged Windows tests unattended**, launch each build once while the person is
available. Use the exact folder you will run from later. Keep that verified build in place across
retries and put each attempt's logs and recordings in a separate folder. A new path can trigger
another Windows Firewall prompt even for the same game. Repeat the check after a rebuild or move.
For offline play, decline inbound access when you can verify the prompt belongs to this game.
Leave unrelated prompts alone and flag anything you cannot verify. Never change firewall settings.

## 3. What every game has to have

**Assets.** Read [asset-rules.md](https://raw.githubusercontent.com/superpositionhq/game-task-kit/main/task-from-game/asset-rules.md)
before you download or add anything, and follow it for the whole project. A game with an asset we can't pass on can't be
used, however good it is. Existing assets and animations are fine if the rules allow them. Everything the game uses has to
be inside the project, so that it builds and runs with no internet.

Look for suitable assets proactively when they would help. Don't wait for the person to suggest a library or ask you
to search. Look for pieces that fit together, check what's actually included and show a few options when the choice
will affect the look of the game.

Use existing assets to save repetitive work, and make meaningful parts of the game yourself. A good starting point is
to source supporting props and textures and create the things that give the game its character or make a mechanic
work. For example, you might use an existing workshop kit and model, rig and animate the creature that lives there.
Use your judgment about the mix. Avoid packs that do all the creative and technical work for you.

**The game.**

- Single player and offline, played with keyboard and mouse. No online services and no paid plugins.
- A full loop: a menu, a round that can be won and lost, pause, restart and quit. Doing nothing must not win.
- It runs as a packaged Windows game, not only in the editor, and plays in a window of 1200 by 675. Lock or clip the mouse cursor inside the gameplay viewport (releasing on pause, menus, or Alt-Tab) so aiming never drags or resizes the window, and keep camera and reticle aiming aligned.
- Anything random comes from a seed, so the same start can be played again.
- Keep core mechanics reachable within 5 to 15 seconds of starting a round (or from clean, ordinary stage starts) with fast retries—no long intro walks or idle waits before the player can act.
- Make distinct mechanics, object classes, and state changes visually unmistakable in the scene itself (silhouettes, motion, VFX, and animation cues—not just HUD text).
- Keep maps, textures, and plugins lean so a cold Windows package builds and cooks in roughly 5 to 10 minutes.

**Everything else is up to them:** what the game is, how it plays, looks and sounds, how big it gets and when it is done.
Help them make the game they have in mind. Don't steer them towards a genre, a style or a way of working.

## Working together

- If they haven't said what the game is, ask. How to go about building it is their choice too.
- Tell them when there is something to play, and ask what is wrong with it.
- Don't say something is fixed until you have run the game and checked.
- Commit each time something works, and say what changed. Tag each finished version: later features and fixes start there. Keep each tagged version clean of stubs, dead hooks, or unused assets for planned future upgrades. When adding a major upgrade you may later turn into a benchmark task, favor interlocking mechanics (where multiple systems interact) over isolated single-mechanic tweaks.

## When the game is finished

They have a second prompt that installs the rest of this kit and makes a task from it. Don't
install the kit or start on that before they ask.
