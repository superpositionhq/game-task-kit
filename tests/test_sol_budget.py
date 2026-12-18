import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"))
import visual_judge as sol


class Budget(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sol_items.json"
        self.rows = [dict(id=str(n), weight=w, type="gradient", criterion_type="Subjective")
                     for n, w in enumerate([10, 10, 7, 3, 10, 10, -7])]

    def budget(self, ids):
        self.path.write_text(json.dumps(ids))
        return sol.budget(self.rows, self.path)

    def test_exact_boundary(self):
        self.assertEqual(self.budget([])[0], set())
        self.assertIn("10/50", self.budget(["2", "3"])[1])
        with self.assertRaisesRegex(ValueError, "13/50"):
            self.budget(["0", "3"])
        self.rows[5]["weight"] = 7
        with self.assertRaisesRegex(ValueError, "10/47"):
            self.budget(["0"])

    def test_invalid(self):
        for ids in [["6"], ["2", "2"], ["missing"], "2", [2]]:
            with self.assertRaises(ValueError):
                self.budget(ids)
        self.rows[0]["type"] = "binary"
        self.rows[1]["criterion_type"] = "Objective"
        for ids in [["0"], ["1"]]:
            with self.assertRaises(ValueError):
                self.budget(ids)

    def test_runtime_guard(self):
        item = self.rows[0]
        direct = lambda _: (1, "computed")
        call = lambda _: sol.evaluate(item, [], None, None)
        self.assertEqual(sol.run_check(item, direct, {}, set()), direct(None))
        with self.assertRaisesRegex(ValueError, "Undeclared"):
            sol.run_check(item, call, {}, set())
        with self.assertRaisesRegex(ValueError, "verified judgment"):
            sol.run_check(item, direct, {}, {"0"})
        with self.assertRaisesRegex(ValueError, "mismatched"):
            sol.run_check(self.rows[1], call, {}, {"1"})
