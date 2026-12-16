# Game task kit

Turn a finished Unreal Engine game into a task that tests how well an AI model can work on it: add a feature or fix a bug without breaking the rest.

## Start here

1. Download `task-from-game.zip` from the [latest release](../../releases/latest) and unzip it. It's about 115 MB. Don't use the green Code button: that copy is missing programs the checker needs.
2. Open Codex in the `task-from-game` folder.
3. Paste this:

> Read SKILL.md in this folder and follow it to turn my finished game into a task. Start with your questions.

It makes maintenance tasks unless you tell it you've been assigned a whole-game task.

You need a Windows 11 PC with an NVIDIA graphics card, Unreal Engine 5.8, and a ChatGPT plan with Codex. For the last test you also need Claude Code; the kit finds it, or helps you install it. Back up your important files first: the AI runs get full access to your PC.

**This is an early version.** If a tool breaks, tell us what you were doing and what it said.

## What's in the repository

| Folder | What it is |
|---|---|
| `task-from-game/` | The instructions Codex follows, and the template for a task |
| `tests/` | Tests for the checker and the model runner |
| `tools/` | Builds the zip for a release |
