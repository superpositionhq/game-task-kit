"""Test the actual headless launcher against a cooperative game and bad peers."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
GRADER = ROOT / "task-from-game/template/tests/grader"
sys.path.insert(0, str(GRADER))
import reactive
import grade

PLAN = {"fps": 60, "frames": 10, "states": {
    "start": [{"when": [["range_cm", ">", 140]], "hold": ["W"]},
              {"when": [], "hold": ["LeftMouseButton"], "goto": "recover"}],
    "recover": [{"when": [["age", ">=", 2]], "goto": "done"}],
    "done": []}}

PEER = """
import json,sys,time
from pathlib import Path
args = dict(x.split('=',1) for x in sys.argv[1:] if '=' in x)
p=Path(args['-KitRoute'])
assert '-nullrhi' in sys.argv and '-UseFixedTimeStep' in sys.argv and args['-FPS']=='60'
distance=int(args['-distance'])
strike=-1
walking=False
for i in range(int(args['-KitSteps'])):
    temp=p/'in.tmp'
    temp.write_text(json.dumps({'frame':i, 'range_cm':distance}))
    temp.replace(p/'observe.json')
    reply=p/'reply.txt'
    limit=time.monotonic()+4
    while True:
        assert time.monotonic()<limit
        try:
            lines=reply.read_text().splitlines()
            reply.unlink()
            break
        except (FileNotFoundError,PermissionError):
            time.sleep(.002)
    assert int(lines[0])==i
    for change in lines[1:]:
        if change=='down W':walking=True
        if change=='up W':walking=False
        if change=='down LeftMouseButton' and distance<=140:strike=i
    if walking:distance-=20
if '-noack' not in sys.argv:(p/'complete.txt').write_bytes(str(i+1).encode())
(p/'status.jsonl').write_text(json.dumps({'phase':'ended','strike':strike})+'\\n')
"""


class Controller(unittest.TestCase):
    def test_wire_numbers_and_reserved_fields(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            route = reactive.Route(PLAN, p)
            obs = p / "observe.json"
            obs.write_text('{"frame":0.0,"range_cm":180.0}')
            route.pump()
            self.assertEqual((p/"reply.txt").read_text().splitlines(), ["0", "down W"])
            (p/"reply.txt").unlink()
            obs.write_text('{"frame":1,"range_cm":130,"range_cm":180}')
            route.pump()
            self.assertIn("Duplicate", route.error)
            self.assertFalse((p/"reply.txt").exists())
            for bad in ({"age": 0}, {"frame": False}, {"frame": .25}):
                with self.assertRaises(ValueError):
                    reactive.Route(PLAN, p).step(dict({"frame": 0, "range_cm": 120}, **bad))

    def test_interruption_cannot_score(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root/"plays"/"test"
            folder.mkdir(parents=True)
            (folder/"play.json").write_text(json.dumps(dict(name="test", ended="incomplete route", seconds=1)))
            with self.assertRaisesRegex(grade.CheckerError, "interrupted"):
                grade.score([], SimpleNamespace(PLAYS=[dict(name="test", route=PLAN)]), root)

    def test_nonreactive_play_keeps_legacy_cache_key(self):
        play = {"name": "menu", "args": [], "timeline": [[1, "key", "Return"]]}
        checks = SimpleNamespace(ENDED={"phase":"ended"}, WINDOW_TITLE="Game")
        legacy = grade.mark([play, checks.ENDED, checks.WINDOW_TITLE, []])
        self.assertEqual(legacy, grade.play_mark(checks, play))
        with self.assertRaises(grade.CheckerError):
            grade.play_mark(checks, dict(play, route=PLAN))

    def test_bounds_and_missing_data(self):
        with tempfile.TemporaryDirectory() as d:
            for sample in ({"frame": 0}, {"frame": 0, "range_cm": float("nan")},
                           {"frame": 1, "range_cm": 2}, {"frame": 0, "range_cm": True}):
                with self.assertRaises(ValueError):
                    reactive.Route(PLAN, Path(d)).step(sample)
            for bad in (0, 7201, 2.5):
                with self.assertRaises(ValueError):
                    reactive.Route(dict(PLAN, frames=bad), Path(d))
            bad = copy.deepcopy(PLAN)
            bad["states"]["start"][0]["hold"] = ["W\nup A"]
            with self.assertRaises(ValueError):
                reactive.Route(bad, Path(d))

    def test_release_and_budget(self):
        route = reactive.Route(PLAN, None)
        events = [route.step({"frame": i, "range_cm": 800})["changes"] for i in range(10)]
        self.assertEqual(events, [[["down", "W"]]] + [[]]*8 + [[["up", "W"]]])
        self.assertEqual(route.state, "start")

    def test_cache_invalidation(self):
        play = {"name": "probe", "args": [], "route": PLAN}
        import checks
        changed = copy.deepcopy(play)
        changed["route"]["states"]["start"][0]["when"][0][2] += 1
        self.assertNotEqual(grade.play_mark(checks, play), grade.play_mark(checks, changed))

    @unittest.skipUnless(os.environ.get("TASK_KIT_SHARED"), "requires win_game_exit")
    def test_headless_repeat_alternative_and_missing_ack(self):
        sys.path.insert(0, str(Path(os.environ["TASK_KIT_SHARED"])/"win_game_exit"))
        self.addCleanup(sys.path.pop, 0)
        with tempfile.TemporaryDirectory() as d:
            peer = Path(d) / "peer.py"
            peer.write_text(PEER)
            popen = subprocess.Popen

            def launch(argv, **kw):
                kw["stderr"] = None
                return popen([sys.executable, *argv], **kw)

            def run(label, distance, extra=()):
                play = dict(name=label, args=[f"-distance={distance}", *extra], route=PLAN, cap_s=8)
                folder = Path(d)/label
                with patch.object(grade.subprocess, "Popen", launch):
                    grade.headless(peer, play, folder, {"phase": "ended"})
                self.assertEqual(grade.Play(folder).ended, "incomplete route" if extra else "ok")
                if not extra:
                    self.assertEqual(len(reactive.verify(PLAN, folder)), PLAN["frames"])
                return ((folder/"decisions.jsonl").read_bytes(),
                        json.loads((folder/"status.jsonl").read_text())["strike"])

            original = run("first", 180)
            self.assertEqual(original[1], 2)
            self.assertEqual(run("second", 180), original)
            self.assertEqual(run("valid_other", 240)[1], 5)
            self.assertEqual(run("unreachable", 800)[1], -1)
            run("broken", 180, ["-noack"])
            trace = Path(d)/"first"/"decisions.jsonl"
            trace.write_bytes(original[0].replace(b"LeftMouseButton", b"RightMouseButton"))
            with self.assertRaisesRegex(ValueError, "Decision mismatch"):
                reactive.verify(PLAN, trace.parent)


if __name__ == "__main__":
    unittest.main()
