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
        no_winbox = patch.dict(os.environ, {"WINBOX_DISABLE": "1", "GRADER_SKIP_DESKTOP_PREFLIGHT": "1"})
        no_winbox.start()
        self.addCleanup(no_winbox.stop)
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
            self.assertFalse(possible or certain, rule)
            self.assertEqual(self.run_("--check-text")[0], 0)
        for limit in ("A tolerance of 5 cm.", "The pass mark is 0.8.", "with a 5% margin of error"):
            text.write_text(limit, encoding="utf-8")
            self.assertEqual(self.run_("--check-text")[0], 0, limit)
        text.write_text("build it")
        game = refs.parent / "starter"
        (game / "Plugins/x").mkdir(parents=True)
        (game / "a.cpp").write_text("float Tolerance = 5;")
        (game / "Plugins/x/README.md").write_text("Sets the tolerance.")
        self.assertEqual(self.run_("--check-text")[0], 0)
        for place in (refs / "README.md", refs.parent / "GDD.md", game / "design.md"):
            place.write_text("See grade.py.")
            self.assertEqual(self.run_("--check-text")[0], 2, place)
            place.unlink()
        with zipfile.ZipFile(game / "design.docx", "w") as z:
            z.writestr("word/document.xml", "<w:p><w:t>One</w:t></w:p><w:p><w:t>See grade</w:t><w:t>.py</w:t></w:p>")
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
        score_doc = json.loads((self.g.ARTIFACTS / "score.json").read_text(encoding="utf-8"))
        status_doc = json.loads((self.g.REWARD.parent / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(score_doc["status"], "scored")
        self.assertEqual(score_doc["exit_code"], 0)
        self.assertEqual(score_doc["elapsed_s"], status_doc["elapsed_s"])
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS)[0], 0)
        self.assertEqual(self.run_(), (2, None))  # an earlier grade's plays are never reused

    def test_targeted_rescore_only(self):
        self.ready()
        self.assertEqual(self.run_(), (0, 1.0))
        called = []
        orig = dict(self.c.CHECKS)
        self.c.CHECKS = {k: (lambda plays, _k=k, _fn=fn: (called.append(_k), _fn(plays))[1]) for k, fn in orig.items()}
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS, "--only", "R02")[0], 0)
        self.assertEqual(called, ["R02"])
        partial_path = next(self.g.ARTIFACTS.glob("partial-rescore-*.json"))
        partial = json.loads(partial_path.read_text(encoding="utf-8"))
        self.assertTrue(partial["partial"])
        self.assertEqual(partial["only"], ["R02"])
        self.assertNotIn("score", partial)
        self.assertEqual([r["id"] for r in partial["items"]], ["R02"])
        self.assertEqual(self.run_("--rescore", self.g.ARTIFACTS, "--only", "R99")[0], 2)
        self.assertEqual(self.run_("--only", "R01")[0], 2)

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
        # a pass mark or points: scores only, and a partial rescore does not clear --status
        checks = self.dir / "tests/grader/checks.py"
        checks.write_text(checks.read_text() + "\n# a new pass mark\n")
        self.assertTrue(all(v.startswith("RESCORE") for v in self.lines().values()))
        self.assertEqual(self.run_("--rescore", result, "--only", "R01")[0], 0)
        self.assertTrue(self.lines()["results/finished"].startswith("RESCORE"))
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

    def test_a_status_file_the_game_keeps_locked_has_no_rows_until_the_play_is_read(self):
        from unittest.mock import patch
        path = self.dir / "status.jsonl"
        path.write_text('{"end": true}\n')
        self.assertTrue(self.g.has_ended(path, {"end": True}))
        with patch.object(self.g.live_read, "read", side_effect=PermissionError(13, "still locked by the game")):
            self.assertEqual(self.g.rows_of(path, 65536), [])
            self.assertRaises(PermissionError, self.g.rows_of, path)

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

    def test_it_refuses_to_start_if_the_text_names_the_grader(self):
        (self.dir / "task/package/environment/inputs/GDD.md").write_text("The ball lands there, within 10 cm per grade.py.")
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
        for said in ("environment/inputs/GDD.md, line 1", "within 10 cm per grade.py", "Why it matters", "What to do",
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


class LauncherAndDeadlineContract(unittest.TestCase):
    """Cross-platform tests for test.bat, dynamic deadline, status.json/reward.txt, exit 42, headless flags, and inner exe."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        before = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
        if str(GRADER) not in sys.path:
            sys.path.insert(0, str(GRADER))
        for name in ("grade", "job_slots", "winbox", "visual_judge", "desktop_guard"):
            sys.modules.pop(name, None)
        self.addCleanup(lambda: [sys.modules.pop(n, None) for n in ("grade", "job_slots", "winbox", "visual_judge", "desktop_guard")])
        self.g = importlib.import_module("grade")
        self.g.PROJECT = self.tmp / "project"
        self.g.REWARD = self.tmp / "logs/verifier/reward.json"
        self.g.ARTIFACTS = self.tmp / "logs/artifacts"

    def test_test_bat_contract(self):
        bat = (GRADER.parent / "test.bat").read_text(encoding="utf-8")
        self.assertIn('"%~dp0python\\python.exe" -I -X utf8 "%~dp0grader\\grade.py"', bat)
        # Stale output cleanup before launch AND after non-zero exit with verification.
        before, after = bat.split('"%~dp0python\\python.exe" -I')
        failure = after.split(":failed")[1]
        for name in ("reward.json", "reward.txt", "score.json", "status.json", "judge_requests.json"):
            for section in (before, failure):
                self.assertIn(f'del /f /q "%VERIFIER_LOGS%\\{name}"', section)
        self.assertIn('if not "%RC%"=="0" goto failed', after)
        self.assertIn('exit /b %RC%', failure)
        self.assertIn('for %%F in (reward.json reward.txt score.json status.json judge_requests.json)', failure)
        self.assertIn('if exist "%VERIFIER_LOGS%\\%%F" echo Failed to clean', failure)
        self.assertIn('if exist "%GRADER_ARTIFACTS%\\score.json" echo Failed to clean', failure)
        self.assertTrue(failure.rstrip().endswith("exit /b %RC%"))

    @unittest.skipUnless(os.name == "nt", "Windows file sharing and cmd.exe")
    def test_locked_reward_keeps_failure_code(self):
        # Execute the actual cleanup branch while this process holds the file open.
        bat = (GRADER.parent / "test.bat").read_text(encoding="utf-8")
        script = self.tmp / "cleanup.bat"
        script.write_text('@echo off\nset "RC=42"\n' + bat.split(":failed")[1])
        env = dict(os.environ, VERIFIER_LOGS=str(self.tmp), GRADER_ARTIFACTS=str(self.tmp))
        with (self.tmp / "reward.json").open("wb"):
            result = subprocess.run(["cmd.exe", "/d", "/c", str(script)], env=env, capture_output=True)
        self.assertEqual(result.returncode, 42)
        self.assertIn(b"Failed to clean", result.stderr)
        self.assertIn(b"reward.json", result.stderr)

    def test_resolve_time_limit_precedence(self):
        grader_dir = self.tmp / "grader"
        task_root = self.tmp / "task"
        grader_dir.mkdir()
        task_root.mkdir()
        # Fallback when nothing is configured: 18000 - 600 = 17400.
        budget, src = self.g.resolve_time_limit(env={}, grader_dir=grader_dir, task_root=task_root)
        self.assertEqual((budget, src), (17400.0, "default"))

        # task.toml [verifier].timeout_sec.
        (task_root / "task.toml").write_text("[verifier]\ntimeout_sec = 7200.0\n", encoding="utf-8")
        budget, src = self.g.resolve_time_limit(env={}, grader_dir=grader_dir, task_root=task_root)
        self.assertEqual((budget, src), (6600.0, "task.toml"))

        # verifier_limit.json takes precedence over task.toml.
        (grader_dir / "verifier_limit.json").write_text(json.dumps({"timeout_sec": 5400}), encoding="utf-8")
        budget, src = self.g.resolve_time_limit(env={}, grader_dir=grader_dir, task_root=task_root)
        self.assertEqual((budget, src), (4800.0, "verifier_limit.json"))

        # GRADER_LIMIT_S env takes highest precedence.
        budget, src = self.g.resolve_time_limit(env={"GRADER_LIMIT_S": "3600"}, grader_dir=grader_dir, task_root=task_root)
        self.assertEqual((budget, src), (3000.0, "GRADER_LIMIT_S"))

        # Small limits below teardown reserve still yield positive budget.
        budget, src = self.g.resolve_time_limit(env={"GRADER_LIMIT_S": "120"}, grader_dir=grader_dir, task_root=task_root)
        self.assertEqual((budget, src), (120.0, "GRADER_LIMIT_S"))

    def test_status_json_and_reward_txt_on_score_deadline_and_error(self):
        from unittest.mock import patch

        rubric = json.loads((GRADER.parent / "rubric.json").read_text(encoding="utf-8"))
        rubric = json.loads(json.dumps(rubric).replace("FILL (example): ", ""))
        fake_checks = SimpleNamespace(
            CHECKS={item["id"]: (lambda plays: (1, "ok")) for item in rubric},
            PLAYS=[{"name": "p1", "args": []}],
            ENDED={"phase": "ended"},
            WINDOW_TITLE="Game",
        )
        # 1) Scored run (missing UEGame.uproject -> clean 0.0 score with reward.json, reward.txt, status.json).
        self.g.PROJECT.mkdir(parents=True)
        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": fake_checks}), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(self.g.REWARD.read_text(encoding="utf-8")), {"reward": 0.0})
        self.assertEqual((self.g.REWARD.parent / "reward.txt").read_text(encoding="utf-8").strip(), "0.0")
        st = json.loads((self.g.REWARD.parent / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["status"], "scored")
        self.assertEqual(st["unfinished_stages"], [])
        self.assertGreaterEqual(st["elapsed_s"], 0.0)

        # 2) DeadlineError -> exit 2, no reward.json/reward.txt, status.json reports deadline + unfinished stages.
        def hit_deadline(*args, **kwargs):
            raise self.g.DeadlineError("the check ran out of time (1 minutes); the last step was: plays")

        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": fake_checks}), \
             patch.object(self.g, "grade", side_effect=hit_deadline), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 2)
        self.assertFalse(self.g.REWARD.exists())
        self.assertFalse((self.g.REWARD.parent / "reward.txt").exists())
        st = json.loads((self.g.REWARD.parent / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["status"], "deadline")
        self.assertEqual(st["unfinished_stages"], ["package", "plays", "score"])

        # 3) CheckerError -> exit 2, no reward.json/reward.txt, status.json reports error.
        def hit_error(*args, **kwargs):
            self.g.CLOCK["done_stages"].add("package")
            raise self.g.CheckerError("broken harness")

        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": fake_checks}), \
             patch.object(self.g, "grade", side_effect=hit_error), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 2)
        self.assertFalse(self.g.REWARD.exists())
        self.assertFalse((self.g.REWARD.parent / "reward.txt").exists())
        st = json.loads((self.g.REWARD.parent / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["status"], "error")
        self.assertEqual(st["unfinished_stages"], ["plays", "score"])

    def test_window_ending_visible_and_foreground(self):
        cases = [
            ("play: no visible 1200x675 game window matched the title", "no window"),
            ("play: no foreground 1200x675 game window matched the title", "no window"),
            ("play: game window did not fit 1200x675", "no window"),
            ("play: game exited during window startup (3)", "crashed"),
            ("play: game or capture ended early (game=0, video=None)", "closed"),
            ("play: Hardware DX12 device unavailable", None),
            ("play: Desktop capture preflight failed: captured frame is solid black", None),
        ]
        for why, want in cases:
            self.assertEqual(self.g.window_ending(why), want, why)

    def test_desktop_capture_preflight_blocks_build_and_play_when_black(self):
        from unittest.mock import patch

        rubric = json.loads((GRADER.parent / "rubric.json").read_text(encoding="utf-8"))
        rubric = json.loads(json.dumps(rubric).replace("FILL (example): ", ""))
        self.g.PROJECT.mkdir(parents=True)
        (self.g.PROJECT / "UEGame.uproject").write_text("{}", encoding="utf-8")

        windowed_checks = SimpleNamespace(
            CHECKS={item["id"]: (lambda plays: (1, "ok")) for item in rubric},
            PLAYS=[
                {"name": "h1", "args": []},
                {"name": "menu", "quick": True, "args": [], "timeline": [[1, "shot", "a"]]},
            ],
            ENDED={"phase": "ended"},
            WINDOW_TITLE="Game",
        )

        # 1) Black desktop frame fails BEFORE package() and play_all() run.
        black = bytes(16 * 16 * 4)
        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": windowed_checks}), \
             patch.object(self.g.desktop_guard, "_is_windows", return_value=True), \
             patch.object(self.g.desktop_guard, "capture_desktop_frame_gdi", return_value=(black, 16, 16)), \
             patch.object(self.g, "package", side_effect=AssertionError("package must not run when desktop is black")) as pkg, \
             patch.object(self.g, "play_all", side_effect=AssertionError("play_all must not run when desktop is black")) as play_all, \
             patch.dict(os.environ, {"GRADER_SKIP_DESKTOP_PREFLIGHT": ""}, clear=False), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 2)
        pkg.assert_not_called()
        play_all.assert_not_called()
        self.assertFalse(self.g.REWARD.exists())
        self.assertFalse((self.g.REWARD.parent / "reward.txt").exists())
        st = json.loads((self.g.REWARD.parent / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["status"], "error")
        self.assertEqual(st["unfinished_stages"], ["package", "plays", "score"])
        self.assertIn("Desktop capture preflight failed", st["reason"])
        self.assertIn("solid black", st["reason"])
        diag = json.loads((self.g.ARTIFACTS / "desktop-preflight.json").read_text(encoding="utf-8"))
        self.assertFalse(diag["ok"])
        self.assertEqual(diag["max_channel"], 0)

        # 2) Non-black desktop frame passes preflight and proceeds to package().
        shutil.rmtree(self.g.ARTIFACTS, ignore_errors=True)
        good = bytes([40, 90, 140, 255]) * (16 * 16)
        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": windowed_checks}), \
             patch.object(self.g.desktop_guard, "_is_windows", return_value=True), \
             patch.object(self.g.desktop_guard, "capture_desktop_frame_gdi", return_value=(good, 16, 16)), \
             patch.object(self.g, "package", return_value=(None, "compile error")) as pkg_ok, \
             patch.dict(os.environ, {"GRADER_SKIP_DESKTOP_PREFLIGHT": ""}, clear=False), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 0)
        pkg_ok.assert_called_once()
        diag_ok = json.loads((self.g.ARTIFACTS / "desktop-preflight.json").read_text(encoding="utf-8"))
        self.assertTrue(diag_ok["ok"])
        self.assertEqual(diag_ok["max_channel"], 140)

        # 3) Headless-only plays skip desktop capture preflight completely.
        shutil.rmtree(self.g.ARTIFACTS, ignore_errors=True)
        headless_checks = SimpleNamespace(
            CHECKS={item["id"]: (lambda plays: (1, "ok")) for item in rubric},
            PLAYS=[{"name": "h1", "args": []}],
            ENDED={"phase": "ended"},
            WINDOW_TITLE="Game",
        )
        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": headless_checks}), \
             patch.object(self.g.desktop_guard, "preflight_desktop_capture", side_effect=AssertionError("should skip for headless-only")), \
             patch.object(self.g, "package", return_value=(None, "compile error")), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox"]):
            rc = self.g.main()
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(self.g.REWARD.read_text(encoding="utf-8")), {"reward": 0.0})

        # 3) --update with a pending windowed play also fails fast before package() when desktop is black.
        saved = self.tmp / "saved_result"
        saved.mkdir()
        (saved / "project.json").write_text(json.dumps(self.g.digest(self.g.PROJECT)), encoding="utf-8")
        with patch.object(self.g, "load_rubric", return_value=rubric), \
             patch.dict(sys.modules, {"checks": windowed_checks}), \
             patch.object(self.g.desktop_guard, "_is_windows", return_value=True), \
             patch.object(self.g.desktop_guard, "capture_desktop_frame_gdi", return_value=(black, 16, 16)), \
             patch.object(self.g, "package", side_effect=AssertionError("package must not run on black desktop during --update")) as pkg_upd, \
             patch.dict(os.environ, {"GRADER_SKIP_DESKTOP_PREFLIGHT": ""}, clear=False), \
             patch.object(sys, "argv", ["grade.py", "--no-winbox", "--update", str(saved)]):
            rc = self.g.main()
        self.assertEqual(rc, 2)
        pkg_upd.assert_not_called()
        self.assertFalse(json.loads((saved / "desktop-preflight.json").read_text(encoding="utf-8"))["ok"])

    def test_window_exit_42_candidate_crash_vs_infra_error(self):
        from unittest.mock import MagicMock, patch
        import contextlib

        @contextlib.contextmanager
        def noop_slot(*a, **kw):
            yield

        fake_game_exit = SimpleNamespace(kill_tree=lambda proc: None)
        play_spec = {"name": "win_play", "args": [], "timeline": [[1, "shot", "a"]]}

        # Exit code 42 -> CandidateCrash recorded as ended="crashed", NOT CheckerError.
        crash_proc = MagicMock(returncode=42)
        crash_proc.communicate.return_value = ("play: candidate process fault -1073741819\n", "")
        folder1 = self.tmp / "plays/p_crash"
        with patch.object(self.g.job_slots, "slot", noop_slot), \
             patch.dict(sys.modules, {"game_exit": fake_game_exit}), \
             patch.object(self.g.winbox, "is_enabled", return_value=False), \
             patch.object(self.g.subprocess, "Popen", return_value=crash_proc):
            self.g.window(self.tmp / "UEGame.exe", play_spec, folder1, "Game")
        self.assertEqual(json.loads((folder1 / "play.json").read_text(encoding="utf-8"))["ended"], "crashed")

        # Non-42 non-zero exit with unrecognised error -> CheckerError (infrastructure fault).
        infra_proc = MagicMock(returncode=1)
        infra_proc.communicate.return_value = ("play: Hardware DX12 device unavailable\n", "")
        folder2 = self.tmp / "plays/p_infra"
        with patch.object(self.g.job_slots, "slot", noop_slot), \
             patch.dict(sys.modules, {"game_exit": fake_game_exit}), \
             patch.object(self.g.winbox, "is_enabled", return_value=False), \
             patch.object(self.g.subprocess, "Popen", return_value=infra_proc):
            with self.assertRaisesRegex(self.g.CheckerError, "Hardware DX12"):
                self.g.window(self.tmp / "UEGame.exe", play_spec, folder2, "Game")

    def test_headless_passes_game_exit_flags_and_nosplash(self):
        from unittest.mock import MagicMock, patch
        import contextlib

        @contextlib.contextmanager
        def noop_slot(*a, **kw):
            yield

        seen_cmds = []

        def fake_popen(cmd, **kwargs):
            seen_cmds.append(cmd)
            return MagicMock()

        fake_game_exit = SimpleNamespace(
            FLAGS=["-ini:Engine:[/Script/Engine.RendererSettings]:r.GenerateMeshDistanceFields=False",
                   "-ini:Engine:[/Script/Engine.RendererSettings]:r.MeshCardRepresentation=False"],
            wait=lambda proc, ended, **kw: "ended",
        )
        exe = self.tmp / "Windows/UEGame/Binaries/Win64/UEGame.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"exe")
        play_spec = {"name": "h1", "args": ["-seed=1"]}

        with patch.object(self.g.job_slots, "slot", noop_slot), \
             patch.dict(sys.modules, {"game_exit": fake_game_exit}), \
             patch.object(self.g.winbox, "is_enabled", return_value=False), \
             patch.object(self.g.subprocess, "Popen", side_effect=fake_popen):
            self.g.headless(exe, play_spec, self.tmp / "plays/h1", {"phase": "ended"})

        cmd = seen_cmds[0]
        self.assertIn("-nosplash", cmd)
        for flag in fake_game_exit.FLAGS:
            self.assertIn(flag, cmd)

    def test_resolve_packaged_exe_prefers_inner_over_bootstrapper(self):
        win_dir = self.tmp / "archive/Windows"
        outer = win_dir / "UEGame.exe"
        inner = win_dir / "UEGame/Binaries/Win64/UEGame.exe"
        inner.parent.mkdir(parents=True)
        outer.write_bytes(b"stub")
        inner.write_bytes(b"real-binary")

        self.assertEqual(self.g.resolve_packaged_exe(outer), inner)
        self.assertEqual(self.g.resolve_packaged_exe(inner), inner)

        # Without inner binary, outer is returned unchanged.
        inner.unlink()
        self.assertEqual(self.g.resolve_packaged_exe(outer), outer)

    def test_package_resolves_inner_exe_and_wraps_with_winbox_when_enabled(self):
        from unittest.mock import MagicMock, patch
        import contextlib

        @contextlib.contextmanager
        def noop_slot(*a, **kw):
            yield

        # Create fake package.py and fake packaged archive with outer + inner exe.
        pkg_dir = self.tmp / "shared/win_package"
        pkg_dir.mkdir(parents=True)
        (pkg_dir / "package.py").write_text("# stub\n", encoding="utf-8")
        self.g.SHARED = self.tmp / "shared"
        self.g.PROJECT.mkdir(parents=True)
        (self.g.PROJECT / "UEGame.uproject").write_text("{}", encoding="utf-8")

        out_root = self.g.ARTIFACTS / "packaged-build"
        outer = out_root / "run-001/archive/Windows/UEGame.exe"
        inner = out_root / "run-001/archive/Windows/UEGame/Binaries/Win64/UEGame.exe"
        inner.parent.mkdir(parents=True)
        outer.write_bytes(b"stub")
        inner.write_bytes(b"real")

        seen_cmd = []

        def fake_run(cmd, **kwargs):
            seen_cmd.append(cmd)
            return SimpleNamespace(returncode=0, stdout=str(outer) + "\n", stderr="")

        fake_find_engine = SimpleNamespace(MISSING="no engine", find_engine=lambda log=None: str(self.tmp / "UE"))
        with patch.object(self.g.job_slots, "slot", noop_slot), \
             patch.dict(sys.modules, {"find_engine": fake_find_engine}), \
             patch.object(self.g.winbox, "is_enabled", return_value=True), \
             patch.object(self.g.winbox, "_is_windows", return_value=True), \
             patch.object(self.g.subprocess, "run", side_effect=fake_run):
            exe, why = self.g.package()

        self.assertIsNone(why)
        self.assertEqual(exe.parts[-4:], ("Windows", "UEGame", "Binaries", "Win64", "UEGame.exe")[-4:])
        self.assertEqual(exe.name, "UEGame.exe")
        self.assertIn("Binaries", exe.parts)
        given = Path(seen_cmd[0][seen_cmd[0].index("--out") + 1])
        self.assertEqual(given, out_root)
        self.assertGreater(len(given.name), 8, "a name of up to 8 characters is looked up in a folder the build may not list")
        # Command was wrapped through winbox and staged package.py outside grader dir.
        self.assertIn("run", seen_cmd[0])
        self.assertIn("--", seen_cmd[0])
        staged_arg = [a for a in seen_cmd[0] if a.endswith("package.py")][0]
        self.assertTrue(Path(staged_arg).is_file())
        self.assertNotIn(str(self.g.SHARED), staged_arg)


class Dx12Portability(unittest.TestCase):
    """Cross-platform tests for DXGI hardware DX12 detection, WARP rejection, VRAM fallback, and optional nvidia-smi."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        before = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
        if str(GRADER) not in sys.path:
            sys.path.insert(0, str(GRADER))
        for name in ("job_slots", "winbox", "window_play", "play"):
            sys.modules.pop(name, None)
        self.js = importlib.import_module("job_slots")

    def test_is_hardware_dx12_adapter_rejects_warp_and_accepts_vendors(self):
        # Reject software flag and Microsoft Basic Render vendor ID (WARP).
        self.assertFalse(self.js._is_hardware_dx12_adapter(0x1414, 0))
        self.assertFalse(self.js._is_hardware_dx12_adapter(0x10DE, self.js.DXGI_ADAPTER_FLAG_SOFTWARE))
        self.assertFalse(self.js._is_hardware_dx12_adapter(0x1414, self.js.DXGI_ADAPTER_FLAG_SOFTWARE))
        # Accept AMD, Intel, NVIDIA, and virtual hardware GPUs.
        self.assertTrue(self.js._is_hardware_dx12_adapter(0x1002, 0))  # AMD
        self.assertTrue(self.js._is_hardware_dx12_adapter(0x8086, 0))  # Intel
        self.assertTrue(self.js._is_hardware_dx12_adapter(0x10DE, 0))  # NVIDIA
        self.assertTrue(self.js._is_hardware_dx12_adapter(0x1AF4, 0))  # Virtual hardware GPU

    def test_enumerate_dx12_hardware_adapters_com_vtables_and_warp_rejection(self):
        import ctypes
        from unittest.mock import patch

        ptr = ctypes.c_void_p
        # Build synthetic COM objects with real C function pointers to exercise vtable slots 0, 2, 10, 12, 14.
        adapters_spec = [
            # 0: Software WARP adapter -> must be rejected.
            {"desc": "Microsoft Basic Render Driver", "vendor": 0x1414, "flags": 2, "vram_mb": 0, "dx12_ok": True, "budget_mb": 0, "usage_mb": 0},
            # 1: Legacy hardware adapter failing D3D12CreateDevice (feature level 11_0) -> must be rejected.
            {"desc": "Old Hardware GPU", "vendor": 0x8086, "flags": 0, "vram_mb": 2048, "dx12_ok": False, "budget_mb": 2048, "usage_mb": 512},
            # 2: AMD Radeon hardware DX12 adapter -> must be accepted with DXGI free VRAM!
            {"desc": "AMD Radeon RX 7800 XT", "vendor": 0x1002, "flags": 0, "vram_mb": 16384, "dx12_ok": True, "budget_mb": 15000, "usage_mb": 3000},
        ]
        keepalive = []
        adapter_objs = {}
        adapter3_objs = {}

        def make_com_obj(slots):
            max_slot = max(slots) + 1
            vtbl = (ptr * max_slot)()
            for idx, cb in slots.items():
                keepalive.append(cb)
                vtbl[idx] = ctypes.cast(cb, ptr)
            keepalive.append(vtbl)
            obj = ptr(ctypes.addressof(vtbl))
            keepalive.append(obj)
            return obj

        for idx, spec in enumerate(adapters_spec):
            def make_a3(sp):
                def qvmi(self_p, node, seg, out_p):
                    info = ctypes.cast(out_p, ctypes.POINTER(self.js._DXGI_QUERY_VIDEO_MEMORY_INFO)).contents
                    info.Budget = sp["budget_mb"] * 1024 * 1024
                    info.CurrentUsage = sp["usage_mb"] * 1024 * 1024
                    return 0
                cb_rel = ctypes.CFUNCTYPE(ctypes.c_long, ptr)(lambda self_p: 0)
                cb_qvmi = ctypes.CFUNCTYPE(ctypes.c_long, ptr, ctypes.c_uint32, ctypes.c_uint32,
                                           ctypes.POINTER(self.js._DXGI_QUERY_VIDEO_MEMORY_INFO))(qvmi)
                return make_com_obj({2: cb_rel, 14: cb_qvmi})

            a3 = make_a3(spec)
            adapter3_objs[idx] = a3

            def make_a1(sp, a3_obj):
                def qi(self_p, iid, out_p):
                    out_p[0] = ctypes.addressof(a3_obj)
                    return 0

                def get_desc1(self_p, desc_p):
                    d = desc_p.contents
                    d.Description = sp["desc"]
                    d.VendorId = sp["vendor"]
                    d.Flags = sp["flags"]
                    d.DedicatedVideoMemory = sp["vram_mb"] * 1024 * 1024
                    return 0

                cb_qi = ctypes.CFUNCTYPE(ctypes.c_long, ptr, ctypes.c_char_p, ctypes.POINTER(ptr))(qi)
                cb_rel = ctypes.CFUNCTYPE(ctypes.c_long, ptr)(lambda self_p: 0)
                cb_desc = ctypes.CFUNCTYPE(ctypes.c_long, ptr, ctypes.POINTER(self.js._DXGI_ADAPTER_DESC1))(get_desc1)
                return make_com_obj({0: cb_qi, 2: cb_rel, 10: cb_desc})

            a1 = make_a1(spec, a3)
            adapter_objs[ctypes.addressof(a1)] = spec
            adapters_spec[idx]["obj"] = a1

        def enum_adapters1(self_p, idx, out_p):
            if idx >= len(adapters_spec):
                return -2005270526  # DXGI_ERROR_NOT_FOUND
            out_p[0] = ctypes.addressof(adapters_spec[idx]["obj"])
            return 0

        cb_f_rel = ctypes.CFUNCTYPE(ctypes.c_long, ptr)(lambda self_p: 0)
        cb_enum = ctypes.CFUNCTYPE(ctypes.c_long, ptr, ctypes.c_uint, ctypes.POINTER(ptr))(enum_adapters1)
        factory_obj = make_com_obj({2: cb_f_rel, 12: cb_enum})

        class FakeDxgi:
            class CreateDXGIFactory1:
                argtypes = None
                restype = None

                def __new__(cls, iid, out_ref):
                    ctypes.cast(out_ref, ctypes.POINTER(ptr)).contents.value = ctypes.addressof(factory_obj)
                    return 0

        class FakeD3D12:
            class D3D12CreateDevice:
                argtypes = None
                restype = None

                def __new__(cls, adapter_p, feature_level, iid, out_dev):
                    assert feature_level == self.js.D3D_FEATURE_LEVEL_11_0
                    spec = adapter_objs[adapter_p.value]
                    return 0 if spec["dx12_ok"] else -2147467259  # E_FAIL

        with patch.object(self.js.os, "name", "nt"), \
             patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True), \
             patch.object(ctypes, "OleDLL", return_value=FakeDxgi, create=True), \
             patch.object(ctypes, "WinDLL", return_value=FakeD3D12, create=True):
            found = self.js.enumerate_dx12_hardware_adapters()
            ready = self.js.dx12_ready()

        self.assertTrue(ready)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["vendor_id"], 0x1002)
        self.assertEqual(found[0]["description"], "AMD Radeon RX 7800 XT")
        self.assertEqual(found[0]["vram_mb"], 16384)
        self.assertEqual(found[0]["free_vram_mb"], 12000)

    def test_gpu_free_uses_dxgi_and_optional_nvidia_smi(self):
        from unittest.mock import patch

        with patch.object(self.js.os, "name", "nt"):
            # AMD DX12 adapter with DXGI free VRAM -> returns DXGI reading without calling nvidia-smi.
            amd = [{"vendor_id": 0x1002, "description": "AMD RX", "vram_mb": 16384, "free_vram_mb": 9200}]
            with patch.object(self.js, "enumerate_dx12_hardware_adapters", return_value=amd), \
                 patch.object(self.js, "_nvidia_smi_free_vram", side_effect=AssertionError("should not call nvidia-smi")):
                self.assertEqual(self.js.gpu_free(), 9200)

            # Intel DX12 adapter without free_vram_mb -> returns None cleanly without calling nvidia-smi.
            intel = [{"vendor_id": 0x8086, "description": "Intel Arc", "vram_mb": 8192, "free_vram_mb": None}]
            with patch.object(self.js, "enumerate_dx12_hardware_adapters", return_value=intel), \
                 patch.object(self.js, "_nvidia_smi_free_vram", side_effect=AssertionError("should not call nvidia-smi")):
                self.assertIsNone(self.js.gpu_free())

            # NVIDIA adapter when DXGI free_vram_mb is None -> optionally queries nvidia-smi.
            nv = [{"vendor_id": 0x10DE, "description": "NVIDIA RTX", "vram_mb": 12288, "free_vram_mb": None}]
            with patch.object(self.js, "enumerate_dx12_hardware_adapters", return_value=nv), \
                 patch.object(self.js, "_nvidia_smi_free_vram", return_value=6400):
                self.assertEqual(self.js.gpu_free(), 6400)

            # NVIDIA adapter when nvidia-smi is missing -> returns None gracefully.
            with patch.object(self.js, "enumerate_dx12_hardware_adapters", return_value=nv), \
                 patch.object(self.js, "_nvidia_smi_free_vram", return_value=None):
                self.assertIsNone(self.js.gpu_free())

    def test_window_play_gpu_check_and_winbox_wiring(self):
        from unittest.mock import patch

        # Load window_play against the synthetic TOOL stub (no TASK_KIT_SHARED required).
        sandbox = self.tmp / "wp_grader"
        shutil.copytree(GRADER, sandbox)
        (sandbox / "shared/win_real_input").mkdir(parents=True)
        (sandbox / "shared/win_real_input/play.py").write_text(TOOL, encoding="utf-8")
        sys.path.insert(0, str(sandbox))
        for name in ("play", "window_play", "grade", "job_slots", "winbox", "visual_judge", "desktop_guard", "focus_probe"):
            sys.modules.pop(name, None)
        self.addCleanup(lambda: [sys.modules.pop(n, None) for n in ("play", "window_play", "grade", "job_slots", "winbox", "visual_judge", "desktop_guard", "focus_probe")])
        wp = importlib.import_module("window_play")
        out = self.tmp / "out"
        out.mkdir()

        # 1) AMD-only DX12 adapter succeeds without nvidia-smi.
        amd = [{"vendor_id": 0x1002, "description": "AMD Radeon RX 7900", "vram_mb": 20480, "free_vram_mb": 14000}]
        with patch.object(wp, "enumerate_dx12_hardware_adapters", return_value=amd), \
             patch.object(wp.subprocess, "run", side_effect=AssertionError("nvidia-smi must not run on AMD")):
            wp.gpu_check(out)
        self.assertIn("AMD Radeon RX 7900", (out / "gpu.txt").read_text(encoding="utf-8"))

        # 2) NVIDIA adapter with missing nvidia-smi still succeeds via DXGI.
        nv = [{"vendor_id": 0x10DE, "description": "NVIDIA RTX 4080", "vram_mb": 16384, "free_vram_mb": 12000}]
        with patch.object(wp, "enumerate_dx12_hardware_adapters", return_value=nv), \
             patch.object(wp.shutil, "which", return_value=None):
            wp.gpu_check(out)
        self.assertIn("NVIDIA RTX 4080", (out / "gpu.txt").read_text(encoding="utf-8"))

        # 3) No hardware DX12 adapters -> writes gpu.txt and raises RuntimeError.
        with patch.object(wp, "enumerate_dx12_hardware_adapters", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "Hardware DX12 device unavailable"):
                wp.gpu_check(out)
        self.assertIn("No hardware DirectX 12 adapter", (out / "gpu.txt").read_text(encoding="utf-8"))

        # 4) wrap_game_for_winbox wraps game when enabled and passes through when disabled.
        game_exe = self.tmp / "Windows/UEGame/Binaries/Win64/UEGame.exe"
        (self.tmp / "Windows/Engine").mkdir(parents=True)
        game_exe.parent.mkdir(parents=True)
        game_exe.write_bytes(b"exe")
        args_enabled = SimpleNamespace(game=game_exe, game_args=["-seed=1"], output=out)
        with patch.object(wp.winbox, "is_enabled", return_value=True), \
             patch.object(wp.winbox, "prepare_packaged_root", return_value=self.tmp / "Windows") as prep:
            wp.wrap_game_for_winbox(args_enabled)
        prep.assert_called_once_with(game_exe.resolve())
        self.assertIn("--", args_enabled.game_args)
        cut = args_enabled.game_args.index("--")
        self.assertEqual(args_enabled.game_args[cut + 1], str(game_exe.resolve()))
        self.assertIn(wp.NO_UDP, args_enabled.game_args[cut + 2:])

        args_disabled = SimpleNamespace(game=game_exe, game_args=["-seed=1"], output=out)
        with patch.object(wp.winbox, "is_enabled", return_value=False):
            wp.wrap_game_for_winbox(args_disabled)
        self.assertEqual(args_disabled.game, game_exe)
        self.assertEqual(args_disabled.game_args, [wp.NO_UDP, wp.NO_PRECACHE, "-seed=1"])

        # 5) _consume_winbox_flags strips custom flags before play.main().
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WINBOX_DISABLE", None)
            os.environ.pop("GRADER_WINBOX_SCOPE", None)
            cleaned = wp._consume_winbox_flags(["--winbox-scope", "S-1-5-21-1-2-3-1001", "--no-winbox", "--timeline", "t.json"])
            self.assertEqual(cleaned, ["--timeline", "t.json"])
            self.assertEqual(os.environ["GRADER_WINBOX_SCOPE"], "S-1-5-21-1-2-3-1001")
            self.assertEqual(os.environ["WINBOX_DISABLE"], "1")


if __name__ == "__main__":
    unittest.main()
