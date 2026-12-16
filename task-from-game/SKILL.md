---
name: task-from-game
description: Turns a finished Unreal game into hard tasks that test an AI coding agent, on the game maker's own Windows PC. Use when a game is finished and its maker wants to make a task from it. Has three modes, tried in order - one-shot the whole game, then parts of it, then suggest what to add when the game is too easy or has no parts left. Works in stages that are locked in order, most expensive to change first, tests the task on one or two OpenAI models in Codex and packs it in the Harbor format for Windows.
---

# Make a task from a finished game

You are helping a game maker whose game is finished. Turn it into a task, prove the task works, test it on one or two
models and pack it. You do the technical work; they play, judge and decide.

**What a task is.** Another AI model gets instructions, pictures of the finished game and a starting project, and has to
build what is asked in one go with no help. A **checker** then builds its game, plays it and scores it from 0 to 1. A
good task is clear, possible and hard.

## The rule everything follows

Some things cost far more to change than others. Most expensive first:

| | If this changes | Redo |
|---|---|---|
| 1 | The finished game | The maker's approval, its own results and the builds made from it. Usually the text and pictures too, and then row 2 |
| 2 | What the model gets: instructions, pictures, starting project | Every model run, and every check that relied on it |
| 3 | A play, changed or added | That play only, for every build and model run (`grade.py --update`) |
| 4 | A check, a pass mark or the points | Score the saved plays again (`grade.py --rescore`). Nothing is played |

- **Get the expensive things right first time.** Each stage below ends with a lock. Don't go on until everything in its
  list is true.
- **Fix a problem as far down as you honestly can.** Suspect the checker before the game. But if the text is unfair, fix
  the text.
- **Never move a pass mark or points because you want a different score.**
- Keep `locks.md`: what was locked and when, and for every lock you open again, why and what it cost.

### Redo as little as possible, as late as possible

Don't work out from memory what a change affects. `grade.py --status <task folder>` compares every saved result and model
run with how things are now, and names the least that has to be redone.

- **Never after one fix.** Keep a list. Finish reading every lost point, fix everything on the list, then redo once.
- **Cheapest first.** Rescore, then the quick check, then the full check, then the model runs. Go on only when the one
  before is right. Before a model run, a fresh agent reads the new text without having to guess.
- **Skip what can't change anything.** If a fix can't move a score across a limit or change whether the task is fair, do
  it with the next redo, or before packing.
- **Look for the cheaper fix first.** If one unclear line is worth few points, take its item out of the rubric and write
  "not scored in this version" beside the line.
- **Two changes to the text need no new runs:** that one, and a typing mistake that couldn't change what a model does.
  Stamp the runs again (`grade.py --stamp`) so `--status` stops asking, and say so in the report.
- **Don't go round in circles.** A check that has been fixed twice and is still wrong is dropped. If the game or the text
  has to be opened a second time after a model run, stop: read the whole thing afresh, and tell the maker what keeps
  going wrong and what it would cost to go on.

## Before you start

Ask for these in one message, with the defaults filled in. "Go" accepts them all.

| Choice | Default | Other options |
|---|---|---|
| Where is the game, and how do you start it? | | |
| Which mode? | 1, one-shot the whole game | 2 or 3, if mode 1 has been done for this game |
| How far should I go? | everything | stop after the first look, before the checker is written |
| Which models? | `gpt-6.2-astra`, then `gpt-6.2-sol` if the task is hard enough | Astra only |
| Time limit for each model run | 8 hours at most; it ends sooner if the model finishes | shorter for one part of a game |

In the same message, get a clear yes to both of these:

- **Model runs use their Codex allowance** and keep the PC busy for hours.
- **A model run has full access to the PC**, because it has to build the game. Important files should be backed up.

Then check the PC: Unreal Engine 5.8, space for at least six copies of the project and its builds, no other editor or
build running, and both models in the Codex model list. If one is missing, ask us; don't swap it. `C:\workspace`,
`C:\tests` and `C:\logs` must not exist yet, because the task uses exactly those folders. If one does, ask before you
touch it. Everything runs on this PC: no virtual machines, no rented ones.

**The folders.** Make `<game>-task` beside the game:

```text
<game>-task/
  finished/        a copy of the game, with its git history. From now on this is the game: fix and add here only
  <task-name>/     one for each task
    package/       a copy of template/ (beside this file): what is sent
    results/       one folder for each build that was checked
    runs/          one folder for each model run
    checks.md  locks.md  report.md
```

**Never change the maker's original.** Copy your own work to another drive before every model run.

## Three modes, in this order

| Mode | The task | When |
|---|---|---|
| **1. One-shot** | Build the whole game from an empty project | Always first. If the whole game isn't hard, its parts won't be either |
| **2. Parts** | Build one part, starting from the game without it | Mode 1 was hard enough, and you want more tasks |
| **3. Add to the game** | None yet: suggest what the maker could add | Mode 1 was too easy, or mode 2 found no good part |

**Hard enough** means Astra scored above 0 and no more than 0.70, the points were lost fairly, and the maker, having played
its game, agrees it falls short. A high score on a game that plays badly is a fault in the checker, not an easy task.

Mode 1 goes through the stages below. Read `parts.md` only when you start mode 2, and `add-to-game.md` only for mode 3.

## Stage 1: lock the game

**Say now if the game is too small.** One room, one mode and a few rules has been too easy: Astra rebuilt a game like that
in 76 minutes and scored 0.96. Games that held up had many systems working on each other, movement and animation polished
for a long time, and looks, sound and menus worth copying. If this one is small, tell the maker and offer mode 3 first.

**The project file has to be called `UEGame.uproject`.** Rename it now, in `finished/`, with everything that has to change
with it. Its C++ module can keep its name if the project still builds.

Add what the checker needs to `finished/` **now**, because adding it later means opening this lock:

- **Start options:** go straight into a match or level, set the random seed, choose the starting situation, play for a
  set time, then exit.
- **A status file,** one JSON row at least every second, also in menus: the time, the phase (menu, playing, paused, won,
  lost), the score, and the few things a rule depends on. Its last row has the phase `ended`. It says what is true in the
  game, not what should be true.
- **An input file** the game can be started with: key presses and mouse moves with their times, sent through the game's
  own controls. Plays without a window need it.
- **Fixed cameras** for pictures, and **a window title** that won't change.
- **Values that can be changed at the start,** without a rebuild, for the few things the maker says matter most and that
  are a matter of taste, such as kick power. Only for you: leave them out of the instructions.

How the game looks and plays must not change. The model has to build all but the last too, so keep them few and simple.

**Lock it when:**

- It builds with the checker's own tool, `tests\grader\shared\win_package\package.py --project <file> --out <folder>`,
  and that **packaged** game starts and plays. Test that one, not the editor.
- Every menu works from every state, including quitting. Nothing breaks when the player does nothing for five minutes.
- The same start with the same seed plays out the same way twice. If that can't be fixed safely, write it down and plan
  to check results over several plays.
- Every asset may be passed on to us and to other companies.
- **The maker has played the packaged game for a full round and says it is finished.** Write down their words. If
  something is wrong, fix it now and have them play again, including what they had already approved.
- The maker has said which things matter most, and which would make the game not worth playing.

Then copy it to `package/solution/project/`.

## Stage 2: lock what the model gets

**The instructions**, `package/instruction.md`. The template has the parts. Number every requirement (G1,
G2, ...), say which ones matter most in case the game is more than a model can finish, and give each "don't" its own
paragraph. If the
exact controls, screen words or file formats make it long, put them in `environment/inputs/GDD.md` and point to it.

**The pictures**, `environment/inputs/assets/refs/`: real ones from the finished game. Each screen, the main view, and
anything whose look is scored. The `README.md` there says for each one what has to match and what may differ. If taking a
picture away would lose nothing, leave it out.

**The starting project**, `environment/inputs/assets/starter/`: it builds and starts, and holds no part of the answer.

**No art is supplied in a whole-game task.** The model makes every model, texture, animation, sound and interface picture
itself. It may use what comes with Unreal, such as its font and basic shapes. A plan of the level may be supplied. Name
only tools the final machine has: Unreal 5.8 and what it installs.

**Which numbers go in the text.** A number a player would say goes in ("first to five", "four minutes", "five kinds of
gun"), and so does one a file format needs. A number that only lives inside a check, or a setting from the game's code,
stays out: say what happens instead. Write "a hard shot from halfway reaches the goal before the keeper can set himself",
not the speed. What feels right was found by trying; the model has to find it too. Sizes the
model can't guess, such as the level's layout, go in the plan of the level, not in the instructions.

**Lock it when:**

- Every line is true of the finished game. Read each one with the packaged game running.
- `checks.md` has a row for every number (G1, G2, ...): how it will be checked, and later which item scores it. A line you
  can't check comes out.
- A fresh agent, given only these files, has listed what it would build and what it would have to guess. Nothing scored
  is in the second list.
- The maker has read the instructions and agrees they describe their game.

### First look, before you write a checker

The checker is the slowest part to make, so find out first whether the task is worth one. Run Astra once with
`run_model.py` (stage 5, steps 1 to 3; there is no checker yet, so no score). Read its log after about 20 minutes: if a
file is missing, a tool doesn't work or it has misunderstood the text, stop it, fix that and start again under a new
name. Otherwise let it finish.

Then the maker plays what it built. **If it is about as good as their own game, the task is too easy:** don't write the
checker, go to mode 3. Otherwise keep the run: it is scored in stage 5. Never take a pass mark from it.

## Stages 3 and 4: the checker

Read `checker.md` now, not before. Stage 3 locks what is played and saved. Stage 4 writes the checks, pass marks and
points, and proves them.

## Stage 5: test it on models, then judge if it is fair

1. Move `C:\tests`, `C:\logs` and what is in `C:\workspace\exports` away. Copy your own work to another drive.
2. From a normal PowerShell window on the PC's own desktop, not as administrator:

   ```powershell
   package\tests\python\python.exe run_model.py --task <task folder> --model gpt-6.2-astra --run astra --hours 8 --game <the maker's game folder>
   ```

   It uses a clean Codex with none of this PC's chats or settings, at the `xhigh` thinking level, stops at the time limit
   and keeps everything in `runs\astra\`. The first time, it asks the maker to sign in to that clean Codex.
3. Read `run.json`. If the model opened one of the folders it names there, or really downloaded something, the run
   doesn't count: keep it, run again under a new name, and say so in the report.
4. Put `runs\astra\built\project` at `C:\workspace\exports\project`, run the full check on it, and move
   `C:\logs\artifacts` to `runs\astra\artifacts`. Copy the video of its longest window play to `runs\astra\gameplay.webm`:
   the client asks for at least 60 seconds of the model's own game being tested.

Astra's run from the first look is the one to score. Run it again only if `--status` says so.

| Astra's score | Do this |
|---|---|
| 0 | Something is wrong with the task, the checker or the run. Find out what before anything else |
| Above 0, up to 0.70 | Judge whether it is fair, below. Then run Sol once. It should not do clearly better than Astra |
| Above 0.70 | Don't run Sol. First make sure the checker isn't paying for things that don't work. If the score is real: mode 3 |

Above about 0.60 is close to the limit: say so in the report. We run the other models ourselves.

**Is it fair?** Read each run from start to finish: what the model understood, what it tried, where it got stuck and why
it stopped. Put every lost point in one group, with the lines of the log or the saved play that show it:

| Why the points were lost | What to do |
|---|---|
| The model understood and didn't manage it | Nothing. This is what a good task looks like |
| The text was unclear, wrong, or left something out | Put it on the list. Cheaper fix first; otherwise open lock 2 |
| The game does it, but the checker said no | Put it on the list, and fix the checks together |
| The PC, Unreal or Codex failed | Run that model again |

Look just as hard at points the model **won**: did the game really do it? Compare the score with what the maker said when
they played Astra's game. If it plays badly but scored well, the checker is missing something.

The task is fair when every lost point is in the first group. Close scores are normal. Report every run, and never run
again just to get a different score.

**What next?** Fair and hard enough: pack it, then ask the maker whether to look for parts (mode 2).

## Stage 6: pack it

`package/` is the Harbor format for Windows. Keep its names exactly. Fill in the `task.toml` fields marked `FILL` and
leave the others.

Leave out `Binaries`, `Intermediate`, `Saved`, `DerivedDataCache`, `.git`, Python caches and every `PUT-HERE.txt`. Check
that large files are real and not Git LFS pointers. Remove passwords, keys, personal names and paths from this PC.

**Last test.** Zip it, unzip it somewhere new, clear `C:\workspace`, `C:\tests` and `C:\logs`, and set up from that copy
alone. Run `solve.ps1` and `grade.py --quick`, which must match the finished game's quick estimate, then `test.bat` on
the untouched start, which must give 0. If any file in `tests\`, the inputs or the finished game changed since the second
full check, do the full check again instead. The results in `evidence/` must come from the files you send. Put the video of
the finished game's longest window play there too, as `playthrough.webm`: one uncut round, from the menu to the end.

Two zips for each task:

- `<task-name>.zip`: what is in `package/`, inside one folder called `<task-name>`. **No model runs in it.**
- `<task-name>-runs.zip`: everything else in the task's folder.

`report.md` is one page: what the task is, every build's score, every model run in a table, whether the task is fair and
why, what the maker said after playing, what isn't checked or rests on the game's own word, faults you fixed in our
tools, and the versions of Unreal, Codex and Windows.

Show the maker the report and the size of the zips. **They send them; you don't upload anything.** Then delete
`C:\codex-clean`: it holds their sign-in.

## Working with the maker

- They answer the first questions, choose a part or an addition, play the finished game, read the instructions, play
  Astra's game, and draw the line on up to three pass marks. Do the rest without them. They can type or dictate.
- When you need them, start with **"Waiting on you:"**. Otherwise start with **"Nothing needed from you"** and say what is
  running. Plain words, one question at a time.
- Never guess how long something will take. Time it, or say you don't know.
- If something unexpected comes up, take the fairer choice, write it down and carry on. Stop only for spending they
  haven't agreed to, opening lock 1 or 2, anything that can't be undone, or a broken PC.
