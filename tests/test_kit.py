"""The task-from-game grader base and model runner, with a fake game, a fake input tool and a fake Codex.

    TASK_KIT_SHARED=<folder of shared pieces> python tests/test_kit.py

Needs the shared win_game_exit piece; without TASK_KIT_SHARED the tests are skipped. No Unreal, any system.
"""
import copy
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

GRADER = Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"
SHARED = os.environ.get("TASK_KIT_SHARED")
GAME = """#!%s
import sys, time
status = [a.split("=", 1)[1] for a in sys.argv if a.startswith("-status=")][0]
f = open(status, "w"); f.write('{"phase": "playing"}\\n'); f.flush()
if "-seed=9" in sys.argv: sys.exit(3)
if "-seed=8" in sys.argv: time.sleep(60)
f.write('{"phase": "won"}\\n{"phase": "ended"}\\n'); f.flush()
"""


@unittest.skipUnless(SHARED, "TASK_KIT_SHARED is not set")
class Kit(unittest.TestCase):
    def test_t3_no_visual_references(self):
        assets = self.dir / "environment/inputs/assets"
        config = self.dir / "task.toml"
        def mode(task_type, vl):
            config.write_text(f'[metadata]\ndevelopment_type="{task_type}"\nvl_dependency="{vl}"', encoding="utf8")
        for folder in ("starter/Content", "resources", "refs"):
            (assets / folder).mkdir(parents=True)
            (assets / folder / "art.png").write_bytes(b"fixture")
        mode("T2", "是")
        self.g.check_t3_images(self.dir)
        mode("T3", "否")
        with self.assertRaisesRegex(self.g.CheckerError, "reference folder"):
            self.g.check_assets(self.dir)
        (assets / "refs/art.png").rename(assets / "view.PNG")
        (assets / "refs").rmdir()
        with self.assertRaisesRegex(self.g.CheckerError, "loose picture"):
            self.g.check_t3_images(self.dir)
        (assets / "view.PNG").unlink()
        doc = self.dir / "instruction.md"
        for text in (r"C:\workspace\inputs\assets\refs\README.md", "![goal](view.png)", "<img src='x'>"):
            doc.write_text(text)
            with self.assertRaisesRegex(self.g.CheckerError, "public instructions"):
                self.g.check_t3_images(self.dir)
        doc.write_text("Use the meadow's style.")
        self.g.check_t3_images(self.dir)
        mode("T3", "是")
        with self.assertRaisesRegex(self.g.CheckerError, "vl_dependency"):
            self.g.check_t3_images(self.dir)

    def test_check_coverage(self):
        from unittest.mock import patch
        with patch.object(sys, "argv", ["grade.py", "--check-coverage", "R01", "R02", "R03"]):
            self.assertEqual(self.g.main(), 0)
        with patch.object(sys, "argv", ["grade.py", "--check-rubric"]):
            self.assertEqual(self.g.main(), 0)
            self.c.CHECKS = {"R01": None, "extra": lambda plays: None}
            with self.assertRaisesRegex(self.g.CheckerError, "missing: R02, R03.*unexpected: extra.*not callable: R01"):
                self.g.check_coverage(["R01", "R02", "R03"], self.c)
            self.assertEqual(self.g.main(), 2)
        self.c.CHECKS = {}
        with patch.object(sys, "argv", ["grade.py"]), patch.object(self.g, "grade") as grade:
            self.assertEqual(self.g.main(), 2)
            grade.assert_not_called()
            self.assertFalse(self.g.REWARD.exists())

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        shutil.copytree(GRADER.parent, self.dir / "tests")
        for piece in ("win_game_exit", "win_engine"):
            shutil.copytree(Path(SHARED) / piece, self.dir / "tests/grader/shared" / piece)
        before = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
        sys.path.insert(0, str(self.dir / "tests/grader"))
        for name in ("grade", "checks", "game_exit"):
            sys.modules.pop(name, None)
        self.g, self.c = importlib.import_module("grade"), importlib.import_module("checks")
        g = self.g
        # Synthetic plays must contend with one another only. A real build on
        # this PC can otherwise consume the two-second timeout fixture.
        from functools import partial
        from unittest.mock import patch
        isolated = patch.object(g.job_slots, "slot", partial(g.job_slots.slot, namespace=self.dir.name))
        isolated.start()
        self.addCleanup(isolated.stop)
        g.PROJECT, g.REWARD = self.dir / "project", self.dir / "logs/verifier/reward.json"
        g.ARTIFACTS = self.dir / "logs/artifacts"
        raw = json.loads((self.dir / "tests/rubric.json").read_text(encoding="utf-8"))
        self.raw, self.rubric = raw, json.loads(json.dumps(raw).replace("FILL (example): ", ""))
        g.load_rubric = lambda: self.rubric
        self.exe = self.dir / "game"
        self.exe.write_text(GAME % sys.executable)
        self.exe.chmod(0o755)
        if os.name == "nt":
            # Windows does not run the fake game's shebang. Keep the real grader
            # arguments and process lifecycle, supplying only its interpreter.
            g.subprocess = SimpleNamespace(**vars(subprocess))
            def launch(argv, **kwargs):
                if argv[0] == str(self.exe):
                    argv = [sys.executable, *argv]
                return subprocess.Popen(argv, **kwargs)
            g.subprocess.Popen = launch
        g.package = lambda: (self.exe, None)
        g.window = self.window
        for folder in ("start", "project"):
            (self.dir / folder).mkdir()
            (self.dir / folder / "UEGame.uproject").write_text("{}")
        (self.dir / "start/Binaries").mkdir()
        (self.dir / "start/Binaries/x").write_text("built")
        self.plays(1, 2)

    def window(self, exe, play, folder, title):
        folder.mkdir(parents=True)
        (folder / "status.jsonl").write_text('{"phase": "playing"}\n')
        (folder / "waits.jsonl").write_text('{"wait": {"phase": "playing"}, "met": true, "waited_s": 1}\n')
        self.g.save(folder, play["name"], "ok", 0)

    def plays(self, first, second, **more):
        self.c.PLAYS = [{"name": f"match_{n}", "quick": n == 1, "args": [f"-seed={s}", "-status={out}/status.jsonl"], **more}
                        for n, s in ((1, first), (2, second))]
        self.c.PLAYS.append({"name": "menu", "quick": True, "args": [], "timeline": [[1, "shot", "a"]]})

    def run_(self, *args):
        sys.argv = ["grade.py", *map(str, args)]
        code = self.g.main()
        return code, json.loads(self.g.REWARD.read_text())["reward"] if self.g.REWARD.exists() else None

    def ready(self):
        (self.dir / "project/new.txt").write_text("made")

    def test_rubric_rules(self):
        faults = self.g.rubric_faults
        self.assertTrue(faults(self.raw))
        self.assertEqual(faults(self.rubric), [])
        for change in (lambda r: r[0].update(weight=13), lambda r: r.pop(), lambda r: r[0].update(weight=7),
                       lambda r: r[0]["levels"].pop("0.75"), lambda r: r[2].update(weight=-10),
                       lambda r: r[1].update(levels={})):
            bad = copy.deepcopy(self.rubric)
            change(bad)
            self.assertTrue(faults(bad))

    def test_evaluation_privacy(self):
        self.package_folder()
        brief = self.dir / "instruction.md"
        for source in (GRADER.parents[1] / "instruction.md", GRADER.parents[2] / "instruction-whole-game.md"):
            brief.write_bytes(source.read_bytes())
            self.assertEqual(self.g.told(self.dir)[0], [], source)
        for leak in ("This is an RL benchmark.", "Handing back the starting project unchanged scores 0.",
                     "A run that downloads anything is void.", "How the game is checked", "The verifier uses hidden tests.",
                     "This is a benchmark task.", "Your submission will be scored.",
                     "LLM-as-a-judge", "See reward.json", "The scoring\nrubric determines partial credit."):
            brief.write_text(leak)
            self.assertEqual(self.g.check_text(self.dir), 2, leak)
        brief.write_text("First to 10 points wins. A goal scores 1 point. Keep the parry window at 190 ms. "
                         "Verify the player can retry. Keep -InputFile and -StatusFile working.")
        self.assertEqual(self.g.told(self.dir), ([], [], []))
        assets = self.dir / "environment/inputs/assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "supplied.md").write_text("See the hidden tests.")
        self.assertEqual(self.g.check_text(self.dir), 2)
        (assets / "supplied.md").unlink()
        (assets / "game.cpp").write_text("// Our grader checks this")
        self.assertTrue(self.g.told(self.dir)[1])

    def test_the_model_is_not_told_how_it_is_marked(self):
        self.package_folder()
        text, refs = self.dir / "instruction.md", self.dir / "environment/inputs/assets/refs"
        refs.mkdir(parents=True)
        for fine in ("First to five wins.", "The window is 1200 by 675.", "A hard shot from halfway beats the keeper."):
            text.write_text(fine)
            self.assertEqual(self.g.told(self.dir), ([], [], []), fine)
        for rule in ("The shield lasts at most 10 seconds.", "His foot is within\n5 cm of the ball.", "within half a second of it",
                     "Damage is 10 ± 2.", "The keeper may hold the ball for at most 6 seconds.", "It may differ by up to 10%."):
            text.write_text(rule, encoding="utf-8")
            certain, possible, _ = self.g.told(self.dir)
            self.assertTrue(possible and not certain, rule)
            self.assertEqual(self.run_("--check-text")[0], 0)
        for bad in ("A tolerance of 5 cm.", "The pass mark is 0.8.", "with a 5% margin of error"):
            text.write_text(bad, encoding="utf-8")
            self.assertEqual(self.run_("--check-text")[0], 2, bad)
        text.write_text("build it")
        game = refs.parent / "starter"
        (game / "Plugins/x").mkdir(parents=True)
        (game / "a.cpp").write_text("float Tolerance = 5;")
        (game / "Plugins/x/README.md").write_text("Sets the tolerance.")
        self.assertEqual(self.run_("--check-text")[0], 0)
        for place in (refs / "README.md", refs.parent / "GDD.md", game / "design.md"):
            place.write_text("Colours match, with some tolerance.")
            self.assertEqual(self.run_("--check-text")[0], 2, place)
            place.unlink()
        with zipfile.ZipFile(game / "design.docx", "w") as z:
            z.writestr("word/document.xml", "<w:p><w:t>One</w:t></w:p><w:p><w:t>A toler</w:t><w:t>ance of 5 cm</w:t></w:p>")
        self.assertIn("design.docx, line 2", self.g.told(self.dir)[0][0])
        (game / "design.docx").unlink()
        (refs.parent / "design.pdf").write_bytes(b"%PDF")
        self.assertEqual(self.g.told(self.dir)[2], ["environment/inputs/assets/design.pdf"])

    def test_a_missing_asset_is_found(self):
        self.package_folder()
        inputs, engine = self.dir / "environment/inputs/assets", self.dir / "engine"
        start, listed = inputs / "starter", inputs / "supplied.md"
        stored = lambda *names: b"".join(len(n + "x").to_bytes(4, "little") + n.encode() + b"\0" for n in names)
        for folder in ("Maps", "Props"):
            (start / "Content" / folder).mkdir(parents=True)
        (start / "UEGame.uproject").write_text("{}")
        level, crate = start / "Content/Maps/Level.umap", start / "Content/Props/SM_Crate_02.uasset"
        level.write_bytes(stored("/Game/Maps/Level", "/Game/Props/SM_Crate", "/Engine/BasicShapes/Cube", "/Script/Engine") +
                          b"noise/Game/Not/AName\0")
        crate.write_bytes(stored("/Game/Props/SM_Crate"))
        listed.write_text("Maps and Props: made for this game")
        self.assertEqual(self.run_("--check-assets")[0], 0)
        self.assertEqual(self.g.asset_faults(start), [])
        listed.write_text("Maps: made for this game")
        self.assertEqual(self.run_("--check-assets")[0], 2)
        listed.write_text("Maps and Props: made for this game")
        crate.unlink()
        self.assertIn("/game/props/sm_crate is missing; Level.umap uses it", self.g.asset_faults(start))
        self.assertEqual(self.run_("--check-assets")[0], 2)
        crate.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
        self.assertIn("LFS", self.g.asset_faults(start)[0])
        crate.write_bytes(stored("/BoughtPack/Wood", "/Inside/Wood", "/BuiltIn/Wood"))
        for place in (engine / "Engine/Plugins/Marketplace/B/BoughtPack.uplugin", engine / "Engine/Plugins/BuiltIn/BuiltIn.uplugin",
                      start / "Plugins/Inside/Inside.uplugin"):
            place.parent.mkdir(parents=True)
            place.write_text("{}")
        faults = self.g.asset_faults(start, engine)
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("boughtpack was installed into Unreal from a store", faults[0])

    def test_the_final_zip_is_compared_with_the_copy_that_was_checked(self):
        self.package_folder()
        other = self.dir.parent / (self.dir.name + "_copy")
        self.addCleanup(shutil.rmtree, other)
        shutil.copytree(self.dir, other)
        (self.dir / "evidence").mkdir()
        (self.dir / "evidence/model-gameplay.webm").write_text("added later")
        self.assertEqual(self.run_("--same-as", other)[0], 0)
        (self.dir / "instruction.md").write_text("build it well")
        self.assertEqual(self.run_("--same-as", other)[0], 2)
        self.assertEqual(self.run_("--same-as", self.dir / "evidence")[0], 2)

    def test_formula(self):
        for levels, want in (((1, 1, 0), 1.0), ((1, 1, 1), 0.65), ((0, 0, 1), 0.0)):
            self.assertEqual(self.g.total(self.rubric, dict(zip(("R01", "R02", "R03"), levels))), want)

    def test_start(self):
        """The untouched start is played like any other build, and has to earn its 0 from the checks."""
        self.assertEqual(self.run_(), (0, 1.0))  # it was never recognised: these checks pay for what was there
        self.assertEqual(self.run_("--baseline", self.g.ARTIFACTS)[0], 2)
        self.c.CHECKS = {"R01": lambda plays: (0, "no"), "R02": lambda plays: (1, "there"), "R03": lambda plays: (1, "broke")}
        self.assertEqual(self.run_("--baseline", self.g.ARTIFACTS)[0], 2)  # points hidden behind a deduction
        self.c.CHECKS = {i: lambda plays: (0, "not there") for i in ("R01", "R02", "R03")}
        self.assertEqual(self.run_("--baseline", self.g.ARTIFACTS)[0], 0)
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS)[0], 0)

    def test_finished_game_and_rescore(self):
        self.ready()
        self.assertEqual(self.run_(), (0, 1.0))
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS)[0], 0)
        self.assertEqual(self.run_(), (2, None))  # an earlier grade's plays are never reused

    def test_crash_and_freeze_are_scored(self):
        self.ready()
        self.plays(1, 9)
        self.assertEqual(self.run_(), (0, 0.75))
        shutil.rmtree(self.dir / "logs")
        self.plays(1, 8, stall_s=3)
        self.assertEqual(self.run_(), (0, 0.75))

    def test_quick_is_an_estimate(self):
        self.ready()
        self.plays(1, 9)  # the crash is in the play the quick check leaves out
        self.assertEqual(self.run_("--quick"), (0, None))
        self.assertEqual(json.loads((self.g.ARTIFACTS / "quick.json").read_text())["score"], 1.0)
        self.assertFalse((self.g.ARTIFACTS / "plays/match_2").exists())
        shutil.rmtree(self.dir / "logs")
        self.assertEqual(self.run_(), (0, 0.75))
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS, "--quick")[0], 0)
        self.assertEqual(json.loads(next(self.g.ARTIFACTS.glob("rescore-*")).read_text())["score"], 1.0)

    def package_folder(self):
        for folder in ("solution/project", "environment/inputs"):
            (self.dir / folder).mkdir(parents=True)
        (self.dir / "instruction.md").write_text("build it")

    def lines(self):
        said, keep = [], self.g.say
        self.g.say = said.append
        try:
            self.assertEqual(self.run_("--status", self.dir / "task")[0], 0)
        finally:
            self.g.say = keep
        return {s.split(": ", 1)[0]: s.split(": ", 1)[1] for s in said if "/" in s.split(": ")[0]}

    def test_status_names_the_least_to_redo(self):
        self.ready()
        self.package_folder()
        result, run = self.dir / "task/results/finished", self.dir / "task/runs/astra"
        self.run_()
        shutil.copytree(self.g.ARTIFACTS, result)
        shutil.copytree(self.g.ARTIFACTS, run / "artifacts")
        self.assertIn("NOT STAMPED", self.lines()["runs/astra"])
        for folder in (result, run):
            self.assertEqual(self.run_("--stamp", folder)[0], 0)
        self.assertEqual(set(self.lines().values()), {"up to date"})
        # a pass mark or points: scores only, and a rescore settles it
        checks = self.dir / "tests/grader/checks.py"
        checks.write_text(checks.read_text() + "\n# a new pass mark\n")
        self.assertTrue(all(v.startswith("RESCORE") for v in self.lines().values()))
        self.run_("--rescore", result)
        self.assertEqual(self.lines()["results/finished"], "up to date")
        # a new play: that play only, for every build
        self.c.PLAYS.append({"name": "match_3", "args": ["-seed=3", "-status={out}/status.jsonl"]})
        self.assertTrue(all(v.endswith("again: match_3") for v in self.lines().values()))
        before = (result / "plays/match_1/play.json").stat().st_mtime_ns
        self.assertEqual(self.run_("--update", result)[0], 0)
        self.assertEqual(before, (result / "plays/match_1/play.json").stat().st_mtime_ns)
        self.assertEqual(self.lines()["results/finished"], "up to date")
        # the text: the model runs, not the finished game's results
        (self.dir / "instruction.md").write_text("build it well")
        now = self.lines()
        self.assertIn("RUN THE MODEL AGAIN", now["runs/astra"])
        self.assertEqual(now["results/finished"], "up to date")
        # the finished game: its own results
        (self.dir / "solution/project/a").write_text("new")
        self.assertIn("REMAKE", self.lines()["results/finished"])

    def test_update_refuses_another_project(self):
        self.ready()
        self.run_()
        self.c.PLAYS.append({"name": "match_3", "args": ["-seed=3", "-status={out}/status.jsonl"]})
        (self.dir / "project/new.txt").write_text("another game")
        self.assertEqual(self.run_("--update", self.g.ARTIFACTS)[0], 2)

    def test_quick_needs_marked_plays(self):
        self.ready()
        for play in self.c.PLAYS:
            play["quick"] = False
        self.assertEqual(self.run_("--quick"), (2, None))

    def test_checker_faults_give_no_score(self):
        self.ready()
        keep = self.c.CHECKS["R01"]
        for broken in (lambda plays: 1 / 0, lambda plays: (0.6, "not a level")):
            self.c.CHECKS["R01"] = broken
            self.assertEqual(self.run_(), (2, None))
            shutil.rmtree(self.dir / "logs", ignore_errors=True)
        self.c.CHECKS["R01"] = keep
        self.g.window = lambda *a: None  # a play that was never made
        self.assertEqual(self.run_(), (2, None))

    def test_build_fault_is_scored_and_pc_fault_is_not(self):
        self.ready()
        self.g.package = lambda: (None, "C++ error")
        self.assertEqual(self.run_(), (0, 0.0))

        def broken():
            raise self.g.CheckerError("disk full")
        self.g.package = broken
        self.assertEqual(self.run_(), (2, None))


    def test_spacing_of_the_status_file_does_not_matter(self):
        self.ready()
        self.exe.write_text(self.exe.read_text().replace('"phase": ', '"phase":').replace('"ended"}', '"ended","time":9}'))
        self.assertEqual(self.run_(), (0, 1.0))

    def test_a_game_that_quits_by_itself_did_not_crash(self):
        self.ready()
        self.exe.write_text(self.exe.read_text().replace("sys.exit(3)", "sys.exit(0)"))
        self.plays(1, 9)
        self.run_()
        self.assertEqual(json.loads((self.g.ARTIFACTS / "plays/match_2/play.json").read_text())["ended"], "closed")

    def test_running_out_of_time_is_never_a_score(self):
        self.ready()
        self.g.TIME_LIMIT = 2
        self.plays(1, 8)  # the second play never ends
        said, keep = [], self.g.say
        self.g.say = lambda text: (said.append(text), keep(text))
        self.assertEqual(self.run_(), (2, None))
        self.assertTrue(any("ran out of time" in s and "last step" in s for s in said))

    def test_a_broken_menu_is_a_deduction(self):
        self.ready()
        real = self.g.window

        def broken(exe, play, folder, title):
            real(exe, play, folder, title)
            with (folder / "waits.jsonl").open("a") as f:
                f.write('{"wait": {"phase": "menu"}, "met": false, "waited_s": 90}\n')
        self.g.window = broken
        self.assertEqual(self.run_(), (0, 0.65))

    def test_window_endings(self):
        for why, want in (("play: game exited during window startup (3)", "crashed"),
                          ("play: game or capture ended early (game=0, video=None)", "closed"),
                          ("play: game or capture ended early (game=-1073741819, video=None)", "crashed"),
                          ("play: no visible 1200x675 game window matched the title", "no window"),
                          ("play: game or capture ended early (game=None, video=1)", None),
                          ("play: nvidia-smi did not list an NVIDIA GPU", None)):
            self.assertEqual(self.g.window_ending(why), want)

    def test_a_changed_input_file_makes_its_play_old(self):
        play = {"name": "a", "args": [r"-input={grader}\inputs\win.jsonl"]}
        (self.dir / "tests/grader/inputs/win.jsonl").write_text("1")
        before = self.g.play_mark(self.c, play)
        (self.dir / "tests/grader/inputs/win.jsonl").write_text("2")
        self.assertNotEqual(before, self.g.play_mark(self.c, play))
        self.assertIn(str(self.g.HERE), self.g.fill(play["args"], self.dir)[0])


TOOL = '''
import json, sys, time
SENT = []
def load_timeline(path):
    rows = json.loads(open(path).read())
    assert [r[0] for r in rows] == sorted(r[0] for r in rows) and all(r[1] != "wait" for r in rows)
    return rows
def wait_until(target, game, video=None):
    while time.monotonic() < target: time.sleep(0.005)
def act(action, values, window, out): SENT.append((action, time.monotonic()))
def session_hop(argv, timeout): return timeout
def main(): pass
'''


@unittest.skipUnless(SHARED, "TASK_KIT_SHARED is not set")
class Waits(unittest.TestCase):
    """window_play.py on a stand-in for the shared tool, which only loads on Windows."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        before = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
        shutil.copytree(GRADER, self.dir / "grader")
        (self.dir / "grader/shared/win_real_input").mkdir(parents=True)
        (self.dir / "grader/shared/win_real_input/play.py").write_text(TOOL)
        sys.path.insert(0, str(self.dir / "grader"))
        for name in ("play", "window_play", "grade"):
            sys.modules.pop(name, None)
        self.w = importlib.import_module("window_play")

    def replay(self, timeline):
        """The loop of the shared tool's replay()."""
        play, path = self.w.play, self.dir / "timeline.json"
        path.write_text(json.dumps(timeline))
        events, origin = play.load_timeline(path), time.monotonic()
        for at, action, *values in events:
            play.wait_until(origin + at, None, None)
            play.act(action, values, "1", self.dir / "window")
        return [(a, t - origin) for a, t in play.SENT], self.w.rows_of(self.dir / "waits.jsonl")

    def test_controlled_focus_row(self):
        from unittest.mock import Mock, patch
        self.w.guard = Mock(hwnd=1)
        out = self.dir / "window"
        out.mkdir()
        with patch.object(self.w.focus_probe, "transfer", return_value={"samples": 16}) as transfer:
            sent, _ = self.replay([[0, "focus_loss", .5], [.01, "shot", "back"]])
            transfer.assert_called_once_with(self.w.guard, .5)
        self.assertEqual([a for a, _ in sent], ["shot"])
        self.assertEqual(json.loads((out / "focus-loss.json").read_text()), {"samples": 16})
        self.assertGreaterEqual(self.w.clock["limits"], .5)

    def test_the_shared_tool_still_works_as_expected(self):
        source = (Path(SHARED) / "win_real_input/play.py").read_text(encoding="utf-8")
        for line in ("events = load_timeline(args.timeline)", "for at, action, *values in events:",
                     "wait_until(origin + at, game, video)", "act(action, values, window, out)",
                     "wait_until(deadline, game, video)", "sys.exit(session_hop(sys.argv[1:], span + 300))",
                     "str(Path(__file__).resolve())", 'os.environ.get("REAL_INPUT_GPU"'):
            self.assertIn(line, source)

    def test_rows_after_a_wait_follow_the_game(self):
        status = self.dir / "status.jsonl"
        status.write_text('{"phase": "menu"}\n')
        timer = threading.Timer(0.6, lambda: status.write_text('{"phase":"menu"}\n{"phase":"playing"}\n'))
        timer.start()
        sent, waits = self.replay([[0, "wait", {"phase": "menu"}, 5], [0.1, "key", "Return"],
                                   [0.1, "wait", {"phase": "playing"}, 5], [0.2, "key", "w"]])
        self.assertTrue(all(w["met"] for w in waits))
        self.assertAlmostEqual(sent[1][1], 0.8, delta=0.25)

    def test_a_wait_that_runs_out_does_not_stop_the_play(self):
        (self.dir / "status.jsonl").write_text('{"phase": "menu"}\n')
        sent, waits = self.replay([[0, "wait", {"phase": "playing"}, 0.3], [0, "key", "w"]])
        self.assertEqual([w["met"] for w in waits], [False])
        self.assertEqual(len(sent), 1)

    def test_bad_waits_are_refused(self):
        for row in ([0, "wait", {}, 5], [0, "wait", {"phase": "x"}, 0]):
            (self.dir / "t.json").write_text(json.dumps([row]))
            self.assertRaises(ValueError, self.w.play.load_timeline, self.dir / "t.json")


CODEX = """#!%s
import os, sys, time
if sys.argv[1:] == ["login", "status"]: sys.exit(0 if os.path.exists(os.environ["CODEX_HOME"] + "/in") else 1)
if sys.argv[1:] == ["--version"]: print("codex-cli test"); sys.exit()
said = sys.stdin.read()
assert "build it" in said and "model_reasoning_effort=xhigh" in sys.argv and "--ignore-user-config" in sys.argv
os.makedirs("exports/project/Saved"); open("exports/project/UEGame.uproject", "w").write("{}")
print('{"type":"item","command":"%%s"}' %% os.environ.get("SAYS", "dir")); sys.stdout.flush()
time.sleep(float(os.environ.get("SLEEPS", 0)))
"""


CLAUDE = """#!%s
import os, sys
if sys.argv[1:] == ["auth", "status"]: sys.exit(0 if os.path.exists(os.environ["CLAUDE_CONFIG_DIR"] + "/in") else 1)
if sys.argv[1:] == ["--version"]: print("claude test"); sys.exit()
assert "build it" in sys.stdin.read() and sys.argv[sys.argv.index("--effort") + 1] == "xhigh" and "CODEX_HOME" not in os.environ
os.makedirs("exports/project"); open("exports/project/UEGame.uproject", "w").write("{}")
print('{"type":"result"}')
"""


@unittest.skipUnless(SHARED, "TASK_KIT_SHARED is not set")
class RunModel(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.dir)
        package = self.dir / "task/package"
        shutil.copytree(GRADER.parent, package / "tests")
        shutil.copytree(Path(SHARED) / "win_engine", package / "tests/grader/shared/win_engine")
        for folder in ("solution/project", "environment/inputs"):
            (package / folder).mkdir(parents=True)
        (package / "instruction.md").write_text("build it")
        (package / "environment/inputs/GDD.md").write_text("rules")
        (self.dir / "bin").mkdir()
        (self.dir / "bin/codex").write_text(CODEX % sys.executable)
        (self.dir / "bin/codex").chmod(0o755)
        (self.dir / "bin/claude").write_text(CLAUDE % sys.executable)
        (self.dir / "bin/claude").chmod(0o755)
        if os.name == "nt":
            for fake in ("codex", "claude"):
                (self.dir / "bin" / fake).rename(self.dir / "bin" / (fake + ".py"))
        for name in ("home", "clean", "claude-clean"):
            (self.dir / name).mkdir()
        (self.dir / "clean/in").write_text("")
        (self.dir / "claude-clean/in").write_text("")
        source = (GRADER.parents[2] / "run_model.py").read_text()
        for old, new in ((r'Path(r"C:\workspace")', f'Path("{self.dir}/workspace")'),
                         (r'Path(r"C:\tests"), Path(r"C:\logs")', f'Path("{self.dir}/tests"), Path("{self.dir}/logs")'),
                         (r'Path(r"C:\codex-clean")', f'Path("{self.dir}/clean")'),
                         (r'Path(r"C:\claude-clean")', f'Path("{self.dir}/claude-clean")')):
            self.assertIn(old, source)
            source = source.replace(old, new.replace("\\", "/"))
        if os.name == "nt":
            # Windows cannot execute a Python shebang. Keep the real discovery and arguments,
            # and only run the fixture with the current interpreter.
            source = source.replace("[agent,", "[sys.executable, agent,")
        (self.dir / "run_model.py").write_text(source)
        shutil.copy(GRADER.parents[2] / "review_numbers.py", self.dir)
        shutil.copy(GRADER.parents[2] / "run_audit.py", self.dir)

    def run_(self, name="astra", hours="1", model="m", **env):
        if os.name == "nt":
            env.update(USERPROFILE=str(self.dir / "home"), APPDATA=str(self.dir / "home/AppData"),
                       PATHEXT=".PY;.EXE", PATH=os.pathsep.join(
                           [str(self.dir / "bin"), str(Path(os.environ["SystemRoot"]) / "System32")]))
        ran = subprocess.run([sys.executable, "run_model.py", "--task", "task", "--game", "game", "--model", model, "--run", name,
                              "--hours", hours], cwd=self.dir, capture_output=True, text=True,
                             env={**os.environ, "HOME": str(self.dir / "home"),
                                  "PATH": f"{self.dir}/bin{os.pathsep}{os.environ['PATH']}", **env})
        path = self.dir / "task/runs" / name / "run.json"
        return ran, json.loads(path.read_text()) if path.is_file() else None

    def test_a_run_is_kept_and_stamped(self):
        ran, result = self.run_()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertTrue(result["handed_back"])
        self.assertEqual(result["private_path_mentions"], [])
        self.assertEqual(result["contamination_review"]["file"], "contamination.json")
        self.assertEqual(result["look_at_these_possible_downloads"], [])
        folder = self.dir / "task/runs/astra"
        self.assertTrue((folder / "made_from.json").is_file() and (folder / "built/project/UEGame.uproject").is_file())
        self.assertFalse((folder / "built/project/Saved").exists())
        self.assertTrue((self.dir / "workspace/inputs/GDD.md").is_file())
        self.assertEqual(self.run_()[0].returncode, 2)  # never written over

    def test_claude_models_run_in_claude_code(self):
        ran, result = self.run_("opus", model="claude-opus-5-5")
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertTrue(result["handed_back"] and result["run_in"].startswith("claude"))
        (self.dir / "claude-clean/in").unlink()
        shutil.rmtree(self.dir / "workspace")
        self.assertIn("claude auth login", self.run_("opus2", model="claude-opus-5-5")[0].stdout)

    def test_claude_is_found_where_its_installer_puts_it(self):
        place = self.dir / "home/.local/bin"
        place.mkdir(parents=True)
        shutil.move(self.dir / ("bin/claude.py" if os.name == "nt" else "bin/claude"), place / "claude")
        path = f"{self.dir}/bin{os.pathsep}/usr/bin{os.pathsep}/bin"
        self.assertEqual(self.run_("opus", model="claude-opus-5-5", PATH=path)[0].returncode, 0)
        (place / "claude").unlink()
        shutil.rmtree(self.dir / "workspace")
        ran = self.run_("opus2", model="claude-opus-5-5", PATH=path)[0]
        self.assertEqual(ran.returncode, 2)
        self.assertIn("winget install Anthropic.ClaudeCode", ran.stdout)

    def test_spoiled_runs_are_found(self):
        for n, (says, key) in enumerate(((f"type {self.dir}/game/Source/a.cpp", "private_path_mentions"),
                                         (str(self.dir / "home/.codex/sessions").replace("/", "\\\\"),
                                          "private_path_mentions"),
                                         ("git clone x", "look_at_these_possible_downloads"))):
            result = self.run_(f"r{n}", SAYS=says)[1]
            self.assertTrue(result[key], says)
            shutil.rmtree(self.dir / "workspace")

    def test_the_time_limit(self):
        result = self.run_(hours="0.0005", SLEEPS="30")[1]
        self.assertTrue(result["timed_out"] and result["handed_back"])

    def test_it_refuses_to_start_if_the_text_gives_a_tolerance(self):
        (self.dir / "task/package/environment/inputs/GDD.md").write_text("The ball lands there, with a tolerance of 10 cm.")
        pending = self.run_()[0]
        self.assertEqual(pending.returncode, 2)
        self.assertIn("review_numbers.py", pending.stdout)
        # Exercise the independent text check even if the reviewer missed the leak.
        subprocess.run([sys.executable, "review_numbers.py", "--task", "task", "--draft"],
                       cwd=self.dir, capture_output=True, check=True)
        review = self.dir / "task/number-review.json"
        entries = json.loads(review.read_text())
        for entry in entries.values():
            entry.update(kind="rule", reason="Simulate a mistaken approval in the fixture")
        review.write_text(json.dumps(entries))
        ran = self.run_()[0]
        self.assertEqual(ran.returncode, 2)
        for said in ("environment/inputs/GDD.md, line 1", "with a tolerance of 10 cm", "Why it matters", "What to do",
                     "Tell the maker", "NOT started"):
            self.assertIn(said, ran.stdout)
        self.assertFalse((self.dir / "task/runs/astra").exists())

    def test_it_refuses_to_start_if_an_asset_is_missing(self):
        maps = self.dir / "task/package/environment/inputs/assets/starter/Content/Maps"
        maps.mkdir(parents=True)
        (maps.parents[1] / "UEGame.uproject").write_text("{}")
        (maps / "Level.umap").write_bytes((14).to_bytes(4, "little") + b"/Game/Props/A\0")
        ran = self.run_()[0]
        self.assertEqual(ran.returncode, 2)
        for said in ("/game/props/a is missing", "Tell the maker", "NOT started"):
            self.assertIn(said, ran.stdout)

    def test_it_refuses_to_start(self):
        (self.dir / "tests").mkdir()
        self.assertEqual(self.run_()[0].returncode, 2)
        (self.dir / "tests").rmdir()
        (self.dir / "clean/in").unlink()
        ran = self.run_()[0]
        self.assertEqual(ran.returncode, 2)
        self.assertIn("codex login", ran.stdout)


if __name__ == "__main__":
    unittest.main()
