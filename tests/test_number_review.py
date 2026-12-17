import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path.insert(0, str(KIT))
import review_numbers as review


class NumberReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.task = Path(tmp.name)
        self.package = self.task / "package"
        self.gdd = self.package / "environment/inputs/assets/GDD.md"
        self.gdd.parent.mkdir(parents=True)
        self.brief = self.package / "instruction.md"
        self.brief.write_text("D01. Build in Unreal Engine 5.8 using Blender 5.2.")
        self.record = self.task / "number-review.json"

    def test_gameplay_and_interface(self):
        self.gdd.write_text("Stand near the body. Sprint faster than walking.")
        self.assertTrue(review.check(self.task))
        self.gdd.write_text("Spawn at (2070,-145). Walk 3.4 m/s. Step within 5.2 metres.\n"
                            "Loot within 2.1 m. Block costs 26. Tap for 190 ms.")
        self.assertEqual(len(list(review.candidates(self.package))), 6)
        self.assertFalse(review.check(self.task))
        self.assertTrue(review.check(self.task, draft=True))
        self.assertFalse(review.check(self.task))
        self.assertFalse(list(self.package.rglob(self.record.name)))

    def test_decisions_follow_text(self):
        self.brief.write_text("A round lasts 60 seconds.")
        review.check(self.task, draft=True)
        rows = json.loads(self.record.read_text())
        next(iter(rows.values())).update(kind="rule", reason="The round ends and the leader wins.")
        self.record.write_text(json.dumps(rows))
        self.assertTrue(review.check(self.task))
        self.gdd.write_text("Collect within 210 cm.")
        self.assertFalse(review.check(self.task))
        review.check(self.task, draft=True)
        self.assertEqual(sum(bool(r["reason"]) for r in json.loads(self.record.read_text()).values()), 1)
        self.gdd.write_text("Collect beside the body.")
        self.brief.write_text("A round lasts 45 seconds.")
        self.assertFalse(review.check(self.task))

    def test_launcher_stops_before_any_model_or_sign_in(self):
        self.gdd.write_text("Set the flight speed to 535 cm/s.")
        run = subprocess.run([sys.executable, str(KIT / "run_model.py"), "--task", str(self.task),
                              "--run", "sample", "--game", str(self.task), "--model", "dummy"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("GDD.md:1", run.stdout)
        self.assertFalse((self.task / "runs").exists())


if __name__ == "__main__":
    unittest.main()
