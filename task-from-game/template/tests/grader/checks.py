"""The plays and checks for this game. This is the only grader code you write.

Everything below is a synthetic fixture for testing the kit's plumbing. Replace it all.
The example status and wait checks alone would be invalid for a real game. For each scored
outcome require independent evidence of the consequence in play, including a counterexample.
"""

# The last row a game writes in its status file when a play is over. Any spacing and extra fields are fine.
ENDED = {"phase": "ended"}
# The game window's title (a regular expression). The instructions have to state it.
WINDOW_TITLE = "Example Game"
# Plays without a window at the same time. Raise it only if the results stay identical.
SIDE_BY_SIDE = 2

# Mark one play of every kind "quick": the quick check runs only those, and every check has to work with them alone.
# {out} is the play's own folder: every play writes its status file to {out}\status.jsonl, with a row at least every
# second. {grader} is this folder: scripted key presses for plays without a window are files in {grader}\inputs.
# A play with a "timeline" runs in a window with real input. Rows are [seconds, action, values...]:
#   [0, "wait", {"phase": "menu"}, 90]   wait until the status file says so, at most 90 s; the clock then restarts at 0
#   [1.0, "click", 1]   [2.0, "move", 600, 340]   [3.0, "keydown", "w"]   [5.0, "keyup", "w"]   [6.0, "shot", "menu"]
# Start with a wait, and put one after every key that changes the screen. A wait that runs out is written down and the
# play goes on, so a missed button costs only its own check.
PLAYS = [
    {"name": "match_1", "quick": True, "args": ["-start=match", "-seed=1", r"-input={grader}\inputs\win.jsonl",
                                                r"-status={out}\status.jsonl"]},
    {"name": "match_2", "args": ["-start=match", "-seed=2", r"-input={grader}\inputs\win.jsonl",
                                 r"-status={out}\status.jsonl"]},
    {"name": "menu", "quick": True, "args": [r"-status={out}\status.jsonl"],
     "timeline": [[0, "wait", {"phase": "menu"}, 90], [1.0, "shot", "title"], [2.0, "key", "Return"],
                  [2.1, "wait", {"phase": "playing"}, 30], [1.0, "shot", "playing"]]},
]


def share(good, all_of):
    """P0: award a gradient step (0, 0.25, 0.5, 0.75 or 1), rounding the share down."""
    return (4 * good // all_of) / 4 if all_of else 0


def matches(plays):
    return [p for name, p in plays.items() if name.startswith("match_")]


# Each check gets the saved plays by name and returns (level, why). It reads; it never plays.
# A deduction returns 1 when the fault was seen and 0 when it was not.
# No evidence never earns a point: with nothing to look at, return 0 and say so. If our own key press never reached the
# game, raise an error instead: that is the checker's fault. No check reads another check's result.
# The status file is the game's own word. Back it up with something the checker saw: a picture, a key and what followed.

# Every planned match counts, also one that crashed, so a crash costs points here and is not a deduction as well.

def match_can_be_won(plays):
    won = sum(any(row.get("phase") == "won" for row in p.status()) for p in matches(plays))
    all_of, finished = len(matches(plays)), sum(p.ok for p in matches(plays))
    return share(won, all_of), f"{won} of {all_of} matches were won; {finished} finished"


def play_starts_from_menu(plays):
    started = any(w["met"] for w in plays["menu"].waits() if w["wait"] == {"phase": "playing"})
    return (1, "Enter starts a match") if started else (0, "Enter did not start a match")


def menu_broke(plays):
    missing = [w for w in plays["menu"].waits() if w["wait"] == {"phase": "menu"} and not w["met"]]
    return (1, "the menu no longer opens") if missing else (0, "the menu still opens")


CHECKS = {"R01": match_can_be_won, "R02": play_starts_from_menu, "R03": menu_broke}
