# The checker: stages 3 and 4

## Stage 3: lock what is played and saved

Decide every play the checker makes: set situations, full matches on fixed seeds, one visit to every screen with real key
and mouse input, and one full round in a window from the menu to the end, at least 60 seconds long. Between them they
win, lose and try again.

**Save more than you need.** A new check on saved plays costs minutes; a new play costs every build again. Put what you
might want in the status file now: where the things that matter are, how fast they move, and which keys the game got.
Plays in a window also save a video, the pictures you ask for, every key with its time, and the game's log.

**The status file is the game's own word, so it never earns points alone.** A game could write the right rows with nothing
behind them. Back every item with something the checker saw itself: a picture, or a key it pressed and what changed
after. We have no tool yet that reads the running game from outside. If an item can only be read from the status file,
keep its points low and name it in the report.

- **Wait for the game, not the clock.** Start every window play with a `wait` row, and put one after each key that changes
  the screen. A fixed delay that is right on this PC is wrong on a slower one.
- **One missed button costs only its own check.** The play goes on after a wait that runs out. Where the game has a second
  way to do the same thing, use it next, so that the rest can still be scored.
- **Read a value once it has settled,** not in the moment it changes.
- End a play as soon as its result is known, but not before everything in it has been saved.
- Plays without a window can run side by side: try 2, then 4, and keep the higher number only if the results are
  identical. Plays that need the window, and builds, run alone.
- The whole check must end within 2 hours on a slower PC. `grade.py` stops at 1 hour 55 with an error that names the last
  step, never a score. Aim for 90 minutes here. Drop repeats before kinds of play.

**Lock it when:** every play has been made twice on the finished version, all of them ended properly, and every line of
`checks.md` can be answered from what was saved.

## Stage 4: checks, pass marks, points

**Most of the checker is already written.** `tests\grader\grade.py` and `tests\grader\shared\` find Unreal, build and
package the game, run the plays, send real keys and mouse moves, know when a play has ended, save everything, apply the
score formula and tell a PC fault from a lost point. Don't rewrite them. You write
them in the package folder:

- `tests\grader\checks.py`: the plays, and one check for each item. Start from the examples in it;
- `tests\rubric.json`: the items and their points;
- `tests\grader\inputs\`: the key presses for plays without a window.

If a shared piece has a fault, fix it and say so in the report, so that everyone gets the fix.

| Command (with `tests\python\python.exe`) | What it does |
|---|---|
| `grade.py --remember-start <folder>` | Records the starting project, which always scores 0. Run it once, and again if the start changes |
| `grade.py --check-rubric` | Checks `rubric.json` against the client's rules below |
| `grade.py --check-assets` | Finds assets that the start or the finished version uses but the package doesn't hold, and supplied ones missing from `supplied.md`. Run it from the package folder |
| `grade.py --check-text` | Refuses tolerances and pass marks in what the model gets, and lists lines that might be one. Run it from the package folder |
| `grade.py --quick` | The build and one play of each kind. An estimate, in `quick.json` |
| `grade.py --rescore <folder> --quick` | The same estimate from a full check's saved plays, to compare with |
| `grade.py --rescore <folder>` | Scores saved plays again without playing |
| `grade.py --update <folder>` | Makes only the plays that are new or changed, then scores. That build has to be in `C:\workspace\exports\project` |
| `grade.py --stamp <folder>` | Notes what a result or model run was made from |
| `grade.py --status <task folder>` | What is out of date, and the least to redo |
| `test.bat` | The real thing: builds, plays, writes `reward.json` |

Copy `tests\` to `C:\tests\` before each check. Afterwards move `C:\logs\artifacts` to `results\<build>\` in the task's
folder, stamp it, and keep that build's project beside it: `--update` needs it at `C:\workspace\exports\project`.
`--stamp` and `--status` run from the package folder, the others from either.

**What the client requires.** They refuse tasks that break these:

- Each item has one main result, an `id` (R01, R02, ...), one of six dimensions, and a weight of **10, 7, 3, -3, -7 or -10**.
  Nothing else is allowed. 10 is for the core of the game, 7 for what clearly matters, 3 for finish.
- At least two items weigh 10 and at least one is a deduction. Deductions add up to less than half of the points.
- An item is all or nothing (`binary`), or has exactly five described levels: 1, 0.75, 0.5, 0.25 and 0 (`gradient`).
- The score is the points earned less deductions, divided by all the points, and never below 0.
- A deduction is for a fault that was seen. Never reward and deduct for the same thing, and never add a deduction only to
  lower scores.
- Every line of the instructions is scored, or says "not scored in this version". Nothing is scored that isn't in
  `rubric.json`.
- The core of the game is proved by playing it with normal input. Never set the score or the win yourself.

| `dimension` | For |
|---|---|
| `完整性` | Completeness: it builds, starts and has what was asked for |
| `可玩性` | Playability: the controls work and the goal can be reached |
| `需求对齐` | Does what the instructions say |
| `美观度与表现质量` | Looks, animation and sound |
| `游戏设计与体验` | Challenge, pacing and feedback |
| `工程与运行质量` | Runs steadily and can still be edited |

**How to choose them well:**

- **Pay for things working in play, not for things existing.** A file, a model or a word on screen earns next to nothing
  by itself. The mode's file says how to split the points.
- **An item that any build would pass tells you nothing.** Take it out.
- **Score a new asset in the running game.** It is there, it is the right size, it does its job, and it isn't a plain
  shape or a supplied asset under another name. Don't score whether it is pretty, or how it was made.
- **Accept other ways of building it.** Never look for a name, a layout or a kind of button the instructions don't give.
- **Don't take points for using or replacing supplied assets,** unless `supplied.md` says that one may not be replaced.
- **If a check is stricter than the text, change the check.** Leave room in every pass mark: don't take it straight from
  the finished version.
- **If a check needs an exact size the model was never given, loosen the check or drop it.** Never add a tolerance, a pass
  mark or a centimetre to the text to make a check fair. Only a rule of the game keeps its number: see `SKILL.md`,
  stage 2.
- **Every check is a measurement.** Never ask an AI model to judge.
- If something never came up in one match, look at another before failing it.
- **Count the plays.** Say how many were planned, finished and broke. One that didn't finish is not met: it is never left
  out of the sum, so too few matches can't earn full points.
- **One fault costs once.** A crash that already lost an item its points is not a deduction as well.
- **Look at the peak as well as the average.** A short burst that breaks the rule disappears in an average.
- **Reading words off the screen is the last resort.** Allow for O and 0 being mixed up, and back it with something else.
- A check that breaks stops the grade with an error. Handle a play that crashed or is empty, and say why in the result.
- **Leave small visual faults to us, unless repairing one is the task:** flicker, clipping, holes, cut-off text. The instructions ask for a game free of
  visible defects, and we add those checks. Don't list them in the text or score them, and don't count that line as
  missing a check.

### Let the maker set the pass marks that are a matter of taste

Some pass marks have no right answer: how far the ball runs ahead at a sprint, how much a foot may slide, how close the
light must be to the pictures. Don't guess these. Show the maker and let them draw the line.

1. **Choose at most three**, from what they said matters most. Only things a person can see or feel straight away. Never
   sound, and never something with a plain right answer, such as the score going up by one.
2. **Show five settings of one build, not five builds.** Start the same packaged game five times with one value changed
   (stage 1): the game as it is, then four steps to plainly wrong. Start with small steps and make them bigger. If too
   much and too little are both wrong, make a row for each. **Never rebuild the game for this.** If something can't be
   changed when the game starts, leave it out, set a generous pass mark and say so in the report.
3. **Show them in order on one page**, numbered, and say exactly what changes. Same moment, same seed, same camera. Use
   pictures for looks and clips of a few seconds for movement. For how something feels, see below.
4. **Ask one question:** "Which is the last one you would accept?"
5. **Put the pass mark halfway** between that setting and the next, as the check measures them. Write their words beside
   it in `checks.md`.

**Feel is decided by playing.** The clips only narrow it down: from them the maker says roughly where it goes wrong. Then
they play the two settings on either side of that point, one straight after the other, and say whether each is
acceptable. If both are or neither is, they play the next one along. If the clips all look the same to them, start with
the middle setting and work outwards.

If they accept all five, the last one wasn't wrong enough: add a worse one. If they accept only the first, the steps were
too big: add smaller ones. Ask once more at most, then use the best answer you have and say so in the report.

Put all the rows on the same page, so they are asked once. The instructions say what should happen, never the pass mark.

### Prove it

Put `environment\inputs\` at `C:\workspace\inputs\` and `tests\` at `C:\tests\`. Run `grade.py --remember-start` on the
start once. Deliver the finished version with `solution\solve.ps1`, and make the other builds from copies of it. A full
check is slow, so only the finished version gets one:

| Build | Check | Should score | If not |
|---|---|---|---|
| The finished version | full, twice | 1.0. At least 0.95, with a reason for every lost point | The checker is too strict or unsteady |
| The untouched start | `test.bat`, takes seconds | 0 | The start wasn't remembered |
| The start with one harmless file added | quick | 0 | It pays for what was already there |
| A near miss: up to three of the items worth 10 almost right, the rest as it was | quick | loses points on those items and no others | It can't tell nearly from right |
| Words only: the right menus, words and status rows with nothing behind them, or a picture that doesn't move | quick | 0 on every item they claim | It believes what the game says |
| The finished version with its insides renamed and rearranged | quick | the same as its quick estimate | It depends on how the game was made |

The mode's file adds two or three more. Start with the quick ones: they find most faults, and the full checks come last,
when nothing is expected to change. **Run the second full check from a fresh copy of the package folder**, so that it also
proves nothing is missing, and keep its results for `evidence\`.

The quick scores are estimates, so one within 0.05 of its limit counts as over it. Change the points or the checks until
they come out right, and score the saved plays again. A check that is still wrong after two fixes is dropped: write down
why, and mark its line "not scored in this version".

**Lock it when** every build comes out right.
