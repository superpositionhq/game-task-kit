# Game task kit

Turn a finished Unreal Engine game into a task that tests how well an AI model can work on it: add a feature or fix a bug without breaking the rest.

**If your game is finished,** paste this into Codex.

> Set up this kit and use it to turn my finished game into a task: https://github.com/superpositionhq/game-task-kit

**If you haven't built it yet,** open Codex and paste this instead, with your idea at the end.

> Set up my PC and build an Unreal game with me. Read this guide first and follow it: https://raw.githubusercontent.com/superpositionhq/game-task-kit/main/task-from-game/build-game.md
>
> If you can't open the guide, stop and tell me.
>
> My game: [describe it here]

Your agent does the rest and asks when it needs you. You need a Windows 11 PC with a DirectX 12 graphics card, Unreal Engine 5.8, and a ChatGPT plan with Codex. Claude Code is optional for an extra local test; SP Lab runs the broader model suite on the cloud after upload.

For Harbor, target the [verified game runners and resource limits](task-from-game/lab-export.md#baked-game-runners). This kit targets Windows PC with Unreal Engine 5.8.4.

**This is an early version.** If something breaks, tell us what you were doing and what it said.

**Review several versions of the same game.** Once the checker works, ask the agent to
[open the local video review](task-from-game/review/guide.md). It can reuse saved runs,
record gameplay, collect timestamped feedback and compare the original and revised checks.
The review desk works without AI reviewer keys.

## For the agent

Someone has asked you to set up this kit and use it. Do this yourself; don't hand them these steps.

**If they are building a game,** you don't need the release. Read [build-game.md](task-from-game/build-game.md) and follow it. It checks the PC, sets up the project and points to the asset rules.

**If the game is finished** and they want a task from it:

1. **Download the release, not this repository.** A clone, or GitHub's "Download ZIP", is missing the programs the checker needs (Python, FFmpeg, Tesseract). In PowerShell, in a folder with a short path such as `C:\game-task-kit`:

   ```powershell
   curl.exe -L -o task-from-game.zip https://github.com/superpositionhq/game-task-kit/releases/latest/download/task-from-game.zip
   Expand-Archive task-from-game.zip -DestinationPath .
   ```

2. Check that `task-from-game\template\tests\python\python.exe` is there. If it isn't, the download is incomplete: try again.
3. Read `task-from-game\SKILL.md` all the way through and follow it. Read the other files only when it says to.
4. Start with its questions. If you don't know where their game is, that is the first one.

Before you install anything else, or run an AI model on their PC, ask them and say plainly what it does.

## What's in the repository

| Folder | What it is |
|---|---|
| `task-from-game/` | The instructions the agent follows, for building a game and for making a task from it, and the template for a task |
| `tests/` | Tests for the checker and the model runner |
| `tools/` | Builds the zip for a release |

## Graphics hardware and local isolation

- **DirectX 12 hardware GPUs (AMD, Intel, NVIDIA):** Windows hardware detection and VRAM checks use DXGI (`CreateDXGIFactory1` / `IDXGIAdapter1::GetDesc1` + `D3D12CreateDevice` feature level `11_0`) and reject software WARP adapters. `nvidia-smi` is optional and used only when an NVIDIA adapter is present.
- **Candidate isolation on Windows:** Formal grading runs isolate candidate build and game processes inside a restricted token, Low Integrity Level, and kill-on-close Job Object (`winbox.py`). For non-elevated local development runs, opt out by setting `WINBOX_DISABLE=1` or passing `--no-winbox` to `grade.py`.
