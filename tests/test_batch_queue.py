import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path[:0] = [str(KIT), str(KIT / "template/tests/grader")]
import batch_queue as q
import visual_judge


class Queue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "pilot.json"
        self.samples = self.root / "samples.jsonl"
        self.samples.write_text('{"time":0,"x":0}\n{"time":1,"x":4}\n')
        q.write(self.plan, dict(steps=[dict(kind="measure", name="first", status=self.samples.name,
                                           queries={"result": {"path": "x"}})]))

    def cli(self, *args):
        return subprocess.run([sys.executable, str(q.__file__), args[0], str(self.root), *args[1:]],
                              capture_output=True, text=True, timeout=25, check=True).stdout

    def test_detached(self):
        self.cli("pause")
        self.cli("enqueue", "--plan", str(self.plan))
        with self.assertRaises(ValueError):
            q.enqueue(self.root, self.plan)
        plan = q.read(self.plan)
        plan["steps"][0]["name"] = "second"
        q.write(self.plan, plan)
        self.cli("enqueue", "--plan", str(self.plan))
        self.assertEqual({r["state"] for r in q.status(self.root).values()}, {"paused"})
        self.cli("resume")
        a, b = json.loads(self.cli("wait", "--timeout", "15")).values()
        self.assertLessEqual(a["ended"], b["started"])
        self.assertEqual(b["completed"], ["second"])
        q.drain(self.root)
        self.assertEqual(list(q.status(self.root).values()), [a, b])

    def test_changed_input_then_review(self):
        first = q.enqueue(self.root, self.plan)
        self.samples.write_text("")
        q.write(self.plan, dict(steps=[dict(kind="audit", name="a", checks=dict(
            weak=dict(positive=[2, 3], negative=[1, 1], threshold=2)))]))
        second = q.enqueue(self.root, self.plan)
        q.drain(self.root)
        rows = q.status(self.root)
        self.assertEqual(rows[first.name]["state"], "failed")
        self.assertEqual(rows[second.name]["state"], "review")


class Visual(unittest.TestCase):
    def test_transport_contract(self):
        item = dict(id="A", description="contact", type="gradient", criterion_type="Subjective",
                    levels={k: "anchor "+k for k in ("0", "0.25", "0.5", "0.75", "1")})
        reply = dict(model="GPT-6.1 Sol", request_id="test", level=.75, reason="brief slip", sufficient=True)
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "solver_name.png"
            image.write_bytes(b"fixture")
            def check(**changes):
                calls = iter(["first", "test", "third"])
                def invoke(request, images):
                    self.assertEqual(images, [b"fixture"])
                    self.assertNotIn("solver_name", str(request))
                    return dict(dict(reply, request_id=next(calls)), **changes)
                return visual_judge.run_check(item, lambda _: visual_judge.evaluate(
                    item, [(1, image)], tmp, invoke), {}, {"A"})
            self.assertEqual(check()[0], .75)
            self.assertEqual(q.read(next(Path(tmp).rglob("decision.json"))), reply)
            for changes in [dict(level=True), dict(level=.7), dict(model="other"),
                            dict(request_id=""), dict(sufficient=False), dict(reason=None)]:
                with self.assertRaises(ValueError):
                    check(**changes)
