import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game"))
import calibration as c


class TestCalibration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.score = self.root / "score.json"
        self.review = self.root / "review.json"
        self.audit = self.root / "audit.md"
        self.audit.write_text("- A01 | Status exploit | fixed | paired miss and hit in trial 2")
        (self.root / "calibration.md").write_text(
            "- F1 | Bad contact | defect | D1 clip 12s\n- F2 | Blue sky | outside | unspecified\n"
            "- C01 | D1 collision | unclear | Reference=clip 3 Attempt=clip 4 Expect=compare recoil")
        package = self.root / "package"
        grader = package / "tests/grader"
        grader.mkdir(parents=True)
        (package / "instruction.md").write_text("D1 Make contact")
        for name in ("grade.py", "checks.py", "probes.py"):
            (grader / name).write_text("raise RuntimeError('must not run')")
        rubric = grader.parent / "rubric.json"
        rubric.write_text(json.dumps([dict(id="R01", type="binary", description="contact", weight=7),
                                      dict(id="R02", type="binary", description="drift", weight=-3)]))
        stamp = hashlib.sha256(json.dumps([c.digest(x) for x in
            (grader / "checks.py", grader / "probes.py", rubric)]).encode()).hexdigest()[:16]
        self.result = dict(score=1, mark=stamp, items=[
            dict(id="R01", weight=7, level=1, why="contact"),
            dict(id="R02", weight=-3, level=0, why="no drift")])
        self.score.write_text(json.dumps(self.result))
        import review_rubric
        review_rubric.review(self.root, draft=True)
        record = self.root / "rubric-review.json"
        rows = json.loads(record.read_text())
        for key, entry in rows.items():
            entry.update(outcome=entry["description"], independence="Distinct event in " + key,
                         decision="verified", scale_reason="Event occurred or absent", evidence="Event trace",
                         requirement="D1", observations=[entry["description"]], scoring_rule="Event occurred",
                         missing_evidence="Missing trace requires review")
        record.write_text(json.dumps(rows))

    def check(self, **kw):
        return c.reconcile(self.root, self.score, self.review, **kw)

    def ready(self, **kw):
        self.check(draft=True, **kw)
        draft = json.loads(self.review.read_text())
        for row in draft["items"].values():
            row.update(verdict="supported", evidence="paired control 4 and clip 12")
        draft["items"]["R01"].update(feedback=["F1", "C01"], verdict="resolved",
                                    evidence="Contact visible in other angle at 12s")
        self.review.write_text(json.dumps(draft))
        return draft

    def test_comparison(self):
        path = self.root / "calibration.md"
        path.write_text("- F1 | Solo | defect | D1 clip")
        self.assertIn("Missing Stage 3", str(c.reconcile(self.root)))
        path.write_text("- C01 | Solo | defect | Reference=clip Attempt=? Expect=fail")
        self.assertIn("needs Reference", str(c.reconcile(self.root)))

    def test_complete_then_stale(self):
        self.ready()
        self.assertEqual(self.check(), [])
        with self.assertRaises(FileExistsError):
            self.check(draft=True)
        (self.root / "package/tests/grader/grade.py").write_text("changed")
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.check()

    def test_unresolved_and_missing(self):
        draft = self.ready()
        item = draft["items"]["R01"]
        item["verdict"] = "supported"
        self.review.write_text(json.dumps(draft))
        self.assertIn("discrepancy", self.check()[0])
        item["feedback"] = []
        self.review.write_text(json.dumps(draft))
        self.assertIn("Unmapped", self.check()[0])
        del draft["items"]["R02"]
        self.review.write_text(json.dumps(draft))
        with self.assertRaises(ValueError):
            self.check()

    def test_negative_weight(self):
        draft = self.ready()
        draft["items"]["R02"]["feedback"] = ["F1"]
        self.review.write_text(json.dumps(draft))
        self.assertIn("R02", self.check()[0])

    def test_audit(self):
        self.assertFalse(c.reconcile(self.root))
        self.audit.write_text("- A1 | Concern | open | See clip")
        self.assertTrue(c.reconcile(self.root))
        self.audit.write_text("- A1 | Concern | partial | See clip")
        with self.assertRaises(ValueError):
            c.reconcile(self.root)

    def test_diagnostic_cannot_pass(self):
        self.score.write_text(json.dumps(self.result["items"]))
        self.ready(diagnostic=True)
        self.assertTrue(self.check(diagnostic=True))
        with self.assertRaises(ValueError):
            self.check()

    def test_changed_score_and_private_location(self):
        with self.assertRaises(ValueError):
            c.reconcile(self.root, self.score, self.root/"package/review.json", draft=True)
        self.ready()
        self.result["items"][0]["level"] = 0
        self.score.write_text(json.dumps(self.result))
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.check()

    def test_reject_duplicate_ids_and_quick(self):
        self.result["items"].append(self.result["items"][0])
        self.score.write_text(json.dumps(self.result))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.check(draft=True)
        quick = self.score.rename(self.root / "quick.json")
        with self.assertRaisesRegex(ValueError, "quick"):
            c.reconcile(self.root, quick, self.review, draft=True)


if __name__ == "__main__":
    unittest.main()
