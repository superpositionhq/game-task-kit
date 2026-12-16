# Game task kit

Turn a finished Unreal Engine game into a task that tests how well an AI model can work on it: add a feature or fix a bug without breaking the rest.

**Using it:** paste this into Codex.

> Set up this kit and use it to turn my finished game into a task: https://github.com/superpositionhq/game-task-kit

Your agent does the rest and asks when it needs you. You need a Windows 11 PC with an NVIDIA graphics card, Unreal Engine 5.8, and a ChatGPT plan with Codex. For the last test you also need Claude Code; the kit finds it, or helps you install it.

**This is an early version.** If something breaks, tell us what you were doing and what it said.

## For the agent

Someone has asked you to set up this kit and use it. Do this yourself; don't hand them these steps.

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
| `task-from-game/` | The instructions the agent follows, and the template for a task |
| `tests/` | Tests for the checker and the model runner |
| `tools/` | Builds the zip for a release |
