"""No launched games, live input, GPU work or production queue names."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path.insert(0, str(KIT))
import jobs
from jobs import cache, events, job_slots, probes


class Slots(unittest.TestCase):
    def setUp(self):
        self.ns = "test-" + uuid.uuid4().hex
        for fn, result in [(job_slots.memory, (32, 10)), (job_slots.gpu_free, 5000), (os.cpu_count, 8)]:
            p = patch.object(os if fn is os.cpu_count else job_slots, fn.__name__, return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def attempt(self, kind):
        out = []
        def try_it():
            try:
                with job_slots.slot(kind, 0, namespace=self.ns):
                    out.append("ok")
            except job_slots.Busy:
                out.append("busy")
        thread = threading.Thread(target=try_it)
        thread.start()
        thread.join(5)
        return out[0]

    def test_slots(self):
        with job_slots.slot("render", 0, namespace=self.ns):
            self.assertEqual(self.attempt("headless"), "ok")
            for kind in ["render", "build", "desktop"]:
                self.assertEqual(self.attempt(kind), "busy")
        with job_slots.slot("desktop", 0, namespace=self.ns):
            self.assertEqual(self.attempt("headless"), "ok")
            for kind in ("desktop", "render", "build"):
                self.assertEqual(self.attempt(kind), "busy")
        with job_slots.slot("headless", 0, namespace=self.ns):
            self.assertEqual(self.attempt("desktop"), "ok")
            self.assertEqual(self.attempt("headless"), "ok")
            self.assertEqual(self.attempt("build"), "busy")
        with job_slots.slot("build", 0, namespace=self.ns):
            for kind in job_slots.KINDS:
                self.assertEqual(self.attempt(kind), "busy")
        with patch.object(job_slots, "memory", return_value=(16, 7)):
            with job_slots.slot("desktop", 0, namespace=self.ns):
                self.assertEqual(self.attempt("headless"), "busy")
        with patch.object(job_slots, "memory", return_value=(16, 7)):
            with job_slots.slot("headless", 0, namespace=self.ns):
                self.assertEqual(self.attempt("headless"), "busy")

    def test_resource_guards(self):
        with patch.object(job_slots, "gpu_free", return_value=500):
            self.assertEqual(self.attempt("render"), "busy")
            self.assertEqual(self.attempt("headless"), "ok")
        with patch.object(job_slots, "memory", return_value=(32, 1)):
            self.assertEqual(self.attempt("headless"), "busy")
        self.assertEqual(self.attempt("build"), "ok")

    def test_desktop_and_headless_share_across_processes(self):
        code = """import job_slots, sys
job_slots.memory = lambda: (32, 10)
job_slots.os.cpu_count = lambda: 8
with job_slots.slot("headless", 0, namespace=sys.argv[1]):
    print("held", flush=True)
    sys.stdin.readline()
"""
        with job_slots.slot("desktop", 0, namespace=self.ns):
            with subprocess.Popen([sys.executable, "-c", code, self.ns], cwd=jobs.GRADER,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
                try:
                    self.assertEqual(p.stdout.readline().strip(), "held")
                    self.assertEqual(self.attempt("headless"), "busy")
                    events = []
                    def report(state, why):
                        events.append(state)
                        if state == "waiting":
                            p.communicate(input="done", timeout=5)
                    def wait_for_slot():
                        with job_slots.slot("headless", 8, report, namespace=self.ns):
                            events.append("entered")
                    worker = threading.Thread(target=wait_for_slot)
                    worker.start()
                    worker.join(10)
                    self.assertEqual(events, ["waiting", "running", "entered"])
                finally:
                    if p.poll() is None:
                        p.kill()

    def test_process_exit_releases_slot(self):
        code = ("import job_slots,sys\nwith job_slots.lock(sys.argv[1]) as acquired:\n"
                " print(acquired,flush=True)\n sys.stdin.readline()\n")
        with subprocess.Popen([sys.executable, "-c", code, self.ns], cwd=jobs.GRADER,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
            try:
                self.assertEqual(p.stdout.readline().strip(), "True")
                with job_slots.lock(self.ns) as acquired:
                    self.assertFalse(acquired)
            finally:
                p.kill()
        with job_slots.lock(self.ns) as acquired:
            self.assertTrue(acquired)


class Files(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)


class Build(Files):
    def setUp(self):
        super().setUp()
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "UEGame.uproject").write_text("{}")
        (self.project / "Config").mkdir()
        (self.project / "Config/S.ini").write_text("one")
        self.calls = 0
        self.revision = 0
        self.storage = self.tmp / "cache"
        for p in (patch.object(cache, "PACKAGER", Path(__file__)),
                  patch.object(cache, "engine_key", lambda path: self.revision),
                  patch.object(cache, "slot", lambda *a, **kw: job_slots.lock("test-" + self.tmp.name))):
            p.start()
            self.addCleanup(p.stop)

    def builder(self, scratch, engine, work):
        self.calls += 1
        self.assertNotEqual(scratch, self.project)
        archive = work / "fixture"
        exe = archive / "Windows/UEGame/Binaries/Win64/UEGame.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"fixture")
        return archive

    def make(self, name, instrument=False, compiler="sdk-A", builder=None):
        return cache.prepare(self.project, self.tmp / "engine", self.storage, self.tmp / name,
                             instrument, compiler, builder=builder or self.builder)

    def test_reuse_and_invalidation(self):
        first = self.make("a")
        Path(first["exe"]).write_bytes(b"corrupted working copy")
        (self.project / "Saved").mkdir()
        (self.project / "Saved/temp").write_text("ignored")
        second = self.make("b")
        self.assertTrue(second["hit"])
        self.assertEqual(Path(second["exe"]).read_bytes(), b"fixture")
        self.assertEqual(self.calls, 1)
        self.assertFalse(self.make("c", compiler="sdk-B")["hit"])
        self.revision = 1
        self.assertFalse(self.make("d")["hit"])
        (self.project / "Config/S.ini").write_text("two")
        self.assertFalse(self.make("e")["hit"])

    def test_corrupt_cache_quarantined(self):
        first = self.make("a")
        next(self.storage.rglob("UEGame.exe")).write_bytes(b"bad")
        self.assertFalse(self.make("b")["hit"])
        self.assertEqual(len(list(self.storage.glob("invalid-*"))), 1)
        self.assertTrue((self.storage / first["key"]).exists())

    def test_plugin_is_private(self):
        def instrumented(scratch, engine, work):
            self.assertTrue((scratch / "Plugins/KitFrames/KitFrames.uplugin").is_file())
            self.assertTrue(jobs.read(scratch / "UEGame.uproject")["Plugins"][0]["Enabled"])
            return self.builder(scratch, engine, work)
        self.make("a", True, builder=instrumented)
        self.assertFalse(self.make("b")["hit"])
        self.assertFalse((self.project / "Plugins").exists())
        self.assertEqual(jobs.read(self.project / "UEGame.uproject"), {})

    def test_incomplete_build_not_cached(self):
        def moving(scratch, engine, work):
            (self.project / "Config/S.ini").write_text("changed during build")
            return self.builder(scratch, engine, work)
        with self.assertRaises(RuntimeError):
            self.make("a", builder=moving)
        self.assertFalse(list(self.storage.glob("*/manifest.json")))


class Signals(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(time=i, a=[dict(x=i, z=20*i-5*i*i)], other=5, phase=i>=2) for i in range(5)]

    def test_event_bounds(self):
        when = dict(field="phase", value=True, edge=True)
        self.assertEqual(probes.measure(self.rows, "a.0.x", since=when, window=[0, 1], agg="mean"), 2.5)
        with self.assertRaises(ValueError):
            probes.event_time(self.rows, dict(when, after=3))
        with self.assertRaises(ValueError):
            probes.measure(self.rows, "other", max_gap=.5)
        with self.assertRaises(ValueError):
            probes.measure(self.rows, "other", window=(9, 10))
        with self.assertRaises(ValueError):
            probes.measure(self.rows, "a.1.x")

    def test_motion(self):
        m = probes.motion(self.rows, ["a.0.x", "a.0.z"])
        self.assertEqual(m["height_range"], 20)
        self.assertEqual(m["median_vertical_acceleration"], -10)
        self.assertEqual(m["peak_deviation"], 5)
        self.assertEqual(probes.motion(self.rows, ["a.0.x"])["peak_deviation"], 0)
        with self.assertRaises(ValueError):
            probes.motion(self.rows[::-1], ["a.0.x"])

    def test_crossing(self):
        q = [dict(time=0, x=-5, y=0), dict(time=.1, x=5, y=0)]
        c = probes.contact(q, ["x"], ["y"], 1, .5)
        self.assertEqual(c["between_sample_crossings"], 1)
        self.assertEqual(c["overlap_samples"], 0)
        self.assertEqual(c["peak_depth"], 1.5)
        self.assertEqual(probes.contact(self.rows, ["a.0.x"], ["other"], 1, 1)["overlap_samples"], 1)

    def test_agreement_and_region(self):
        self.assertEqual(probes.agreement([(0, 1), (1, 2)], [(1, 1)], 0, lag=1)["fraction"], .5)
        with self.assertRaises(ValueError):
            probes.agreement([(0, 1)], [(5, 2)], 1)
        roi = probes.region(bytes([255,0,0,0,0,0]), 2, 1, [0,0,1,1], previous=bytes(6))
        self.assertEqual(roi["changed"], .5)
        self.assertEqual(roi["rgb"][0], 127.5)

    def test_thresholds(self):
        for a, b, verdict in [([4,4.1], [1,1], "stable"), ([2.6,3], [1,1], "fragile"),
                              ([3,4], [2.5,2], "wrong-side")]:
            self.assertEqual(probes.stability(a,b,2.5)["verdict"], verdict)
            self.assertEqual(probes.stability([-x for x in a],[-x for x in b],-2.5,"le")["verdict"], verdict)
        self.assertEqual(probes.stability([3,3], [1,1], 2.5, resolution=1)["verdict"], "fragile")
        for bad in ([1], [float("nan"),3]):
            with self.assertRaises(ValueError):
                probes.stability(bad, [2,2], 1)


class Worker(Files):
    def setUp(self):
        super().setUp()
        self.plan = self.tmp / "plan.json"
        self.job = self.tmp / "job"
        self.data = self.tmp / "samples.jsonl"
        self.data.write_text('{"time":0,"x":0}\n{"time":1,"x":4}\n')

    def execute(self, steps):
        jobs.write(self.plan, dict(steps=steps))
        with patch.object(sys, "argv", ["jobs.py", "run", str(self.job), "--plan", str(self.plan)]):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                return jobs.main()

    def test_progress_resume_after_fault(self):
        read = dict(kind="measure", name="first", status=self.data.name, queries={"result":{"path":"x"}})
        self.assertEqual(self.execute([dict(read,name="missing",status="second.jsonl"), read]), 2)
        initial = (self.job/"first.done.json").read_bytes()
        (self.tmp/"second.jsonl").write_bytes(self.data.read_bytes())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(jobs.run(self.job), 0)
        self.assertEqual((self.job/"first.done.json").read_bytes(), initial)
        self.assertEqual(jobs.read(self.job/"progress.json")["state"], "finished")

    def test_review(self):
        self.assertEqual(self.execute([dict(kind="audit", name="a", checks=dict(
            weak=dict(positive=[2,3],negative=[1,1],threshold=2)))]), 3)
        self.assertEqual(jobs.read(self.job/"progress.json")["state"], "review")

    def test_event_proof_and_shared_frame(self):
        rules = events.rules({"hit": {"field":"x","value":4},"ready":{"field":"time","op":"ge","value":1}})
        for i in range(2):
            (self.tmp/f"hit-{i:04d}.txt").write_text("event-0000.png")
        (self.tmp/"status.jsonl").write_bytes(self.data.read_bytes())
        with self.assertRaises(FileNotFoundError):
            events.read_live(self.tmp, rules)
        with patch.object(events, "validate_png") as validate:
            captures = events.read_live(self.tmp, rules)
            self.assertEqual(captures["hit"], captures["ready"])
            validate.assert_called_once()
        with self.assertRaises(ValueError):
            events.rules({"../evil":{"field":"time","value":1}})


if __name__ == "__main__":
    unittest.main()
