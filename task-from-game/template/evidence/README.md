# The validation run

**PC:** FILL: Windows version, CPU, memory, GPU and driver, Unreal Engine version.

**Steps:** unzip the task into a new folder; copy `tests\` to `C:\tests\` and `environment\inputs\` to `C:\workspace\inputs\`;
run `solution\solve.ps1`, then `C:\tests\test.bat`. Do the same with the untouched starting project.

| Build | Expected | Actual | Exit code | Time |
|---|---:|---:|---:|---:|
| Finished game | 1.0 | FILL | FILL | FILL |
| Untouched start | 0.0 | FILL | FILL | FILL |

`playthrough.mp4` is one uncut round of the finished game, from the menu to the end. FILL: played by the maker, or by the
checker with real key presses.

`model-gameplay.webm` is at least 60 seconds of the game a tested model made, being played. FILL: which model.

Each folder in `records/` has `test.log`, `reward.json`, `score.json`, `exit.txt` and `machine.txt`.
