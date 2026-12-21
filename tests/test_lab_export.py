"""Offline conversion, launcher and broker contract tests. No game or judge execution."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

KIT = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path[:0] = [str(KIT), str(KIT / "template/tests/grader")]
import audit_package
import export_lab_package as lab
import grade
import sol_client
import visual_judge


class Export(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.root = self.work / "buyer"
        self.out = self.work / "lab.zip"
        shutil.copytree(KIT / "template", self.root)
        path = self.root / "task.toml"
        path.write_text(path.read_text(encoding="utf8").replace("FILL", "sample").replace(
            "minutes = 0", "minutes = 90").replace("43200", "28800"), encoding="utf8")
        (self.root / "GDD.md").write_text("design")
        (self.root / "CHANGES.md").write_text("# 1.0.0\nInitial")
        (self.root / "runs.zip").write_bytes(b"private")
        self.start = self.root / "environment/inputs/assets/starter/UEGame.uproject"
        self.start.parent.mkdir(parents=True, exist_ok=True)
        self.start.write_text('{"FileVersion":3,"EngineAssociation":"5.8.2"}')

    def build(self, **kwargs):
        lab.export(self.root, self.out, **kwargs)
        with zipfile.ZipFile(self.out) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_conversion(self):
        files = self.build()
        t = tomllib.loads(files["task.toml"].decode())
        self.assertEqual(t["schema_version"], "1.4")
        self.assertNotIn("version", t)
        self.assertEqual(t["metadata"]["expert_time_estimate_hours"], 1.5)
        self.assertEqual(t["metadata"]["category"], "Software")
        self.assertEqual(t["metadata"]["game_runtime"], dict(engine_version="5.8.2", target_platform="pc"))
        self.assertEqual(t["verifier"]["environment_mode"], "separate")
        for env in (t["environment"], t["verifier"]["environment"]):
            self.assertEqual((env["os"], env["gpus"], env["network_mode"]), ("windows", 1, "no-network"))
            self.assertNotIn("docker_image", env)
        self.assertEqual(json.loads(files["evidence/buyer_metadata.json"])["domain"], "游戏开发")
        self.assertEqual(files["environment/inputs/assets/GDD.md"], b"design")
        self.assertFalse(any(p.startswith("evidence/records") or p in ("GDD.md", "CHANGES.md", "runs.zip") for p in files))
        for path in ("README.md", "evidence/README.md", "evidence/CHANGES.md", "tests/grader/grade.py"):
            self.assertIn(b"1.0.0", files[path])
        self.assertEqual(tomllib.loads(lab.read(self.root / "task.toml"))["version"], "1.3")
        self.assertEqual(files["instruction.md"], (self.root / "instruction.md").read_bytes())
        findings = []
        audit_package.check_launcher(self.root, findings)
        self.assertEqual(findings, [])

    def test_approved_duration_and_external_mount(self):
        path = self.root / "task.toml"
        path.write_text(lab.read(path).replace("28800", "43200"), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "research"):
            self.build()
        files = self.build(research=("study", "v1"), bundle=("a"*64, "/workspace/inputs/assets/starter"))
        t = tomllib.loads(files["task.toml"].decode())
        self.assertEqual(t["agent"]["timeout_sec"], 43200)
        self.assertEqual(t["metadata"]["lab"]["research_version"], "v1")
        self.assertEqual(t["metadata"]["lab"]["start_bundle"]["sha256"], "a"*64)
        self.assertNotIn(self.start.relative_to(self.root).as_posix(), files)

    def test_reject_invalid(self):
        for key, value in (("expert_time_minutes", 0), ("expert_time_minutes", 6001), ("ue_version", "5.8.*"),
                           ("task_id", "FILL"), ("task_version", "1.0"), ("task_id", "../x")):
            source = tomllib.loads(lab.read(self.root / "task.toml"))
            source["metadata"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.manifest(source)
        with self.assertRaises(ValueError):
            self.build(bundle=("a"*64, "/workspace/inputs/../tests"))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.build(reference=self.work)
        (self.root / "README.md").write_text("Version 0.1.1")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_reference_mapping_only_in_temp_fixture(self):
        ref = self.work / "unit-test-only"
        ref.mkdir()
        (ref / "machine.txt").write_text("Unit fixture version 1.0.0")
        (ref / "exit.txt").write_text("0")
        (ref / "reward.json").write_text('{"reward":1}')
        (ref / "status.json").write_text('{"status":"scored","elapsed_s":1}')
        rows = [dict(id=f"R0{i}", level=int(i != 3)) for i in range(1, 4)]
        score = ref / "score.json"
        score.write_text(json.dumps(dict(score=1, items=rows, task_version="1.0.1")))
        with self.assertRaisesRegex(ValueError, "version"):
            self.build(reference=ref)
        score.write_text(json.dumps(dict(score=1, items=rows, task_version="1.0.0")))
        files = self.build(reference=ref)
        mapped = json.loads(files["evidence/records/reference/score.json"])["items"][-1]
        self.assertEqual((mapped["occurrence"], mapped["satisfaction"]), (0, 1))
        self.assertNotIn("occurrence", json.loads(score.read_bytes())["items"][-1])
        if os.getenv("LAB_OFFLINE_CHECKS"):
            from verifier_qc.plugins import ue5
            issues = []
            docs = {k: v.decode() for k, v in files.items() if k.endswith((".json", ".md", ".txt", ".py"))}
            ue5.receipts(docs, "1.0.0", lambda *args, **kw: issues.append(args), "evidence/records/reference/")
            self.assertEqual(issues, [])

    @unittest.skipUnless(os.getenv("LAB_OFFLINE_CHECKS"), "requires Lab formats and verifier-qc")
    def test_lab(self):
        from formats._harbor import checks, source
        from verifier_qc.plugins import ue5
        from verifier_qc.profiles import resolve_rules
        files = self.build()
        options = checks.Options(allowed_schema_versions=("1.4",), allowed_os=("windows",),
                                 verifier_profile="ue5", expected_engine_version="5.8.2", expected_target_platform="pc",
                                 require_gpu=True, allow_evidence_dir=True, max_verifier_timeout_sec=18000,
                                 max_cpus=8, max_memory_mb=32768, max_storage_mb=65536)
        report = checks.validate(source.from_files(files), options).report
        print("formats", report.errors(), report.warnings())
        self.assertTrue(report.valid, report.found)
        view = self.work / "unpacked"
        with zipfile.ZipFile(self.out) as z:
            z.extractall(view)
        issues = []

        def add(stage, family, code, path, message, **details):
            issues.append((stage, family, code, path, details.get("block")))
        rules = resolve_rules("ue5")
        ue5.inspect_spec(view, add=add, rules=rules)
        ue5.inspect_static(ue5.load_stage_docs(ue5.DirPackageView(view)), "sample", add, rules=rules)
        print("UE5 issues", issues)
        self.assertFalse([i for i in issues if i[3] == "tests/test.bat" or i[2] == "missing_version"])
        self.assertTrue(any(i[2] == "missing_record" for i in issues))
        bat = files["tests/test.bat"].decode()
        for defect, broken in (
            ("stale_reward", bat.replace("del /f /q", "echo", 1)),
            ("failure_exit", bat.replace("exit /b %RC%", "exit /b 0")),
        ):
            issues.clear()
            ue5.inspect_static({"tests/test.bat": broken}, "sample", add, rules=rules)
            self.assertIn((1, "F1", defect, "tests/test.bat", True), issues)


class Broker(unittest.TestCase):
    def test_pending_grade_never_writes_reward(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "UEGame.uproject").write_text("{}")
            logs = root / "logs"
            checks = SimpleNamespace(PLAYS=[dict(name="one")])
            def deferred(*args, pending):
                pending.append(object())
                return None, []
            with (patch.object(grade, "REWARD", logs / "reward.json"),
                  patch.object(grade, "ARTIFACTS", root / "artifacts"),
                  patch.object(grade, "PROJECT", root),
                  patch.dict(grade.CLOCK),
                  patch.object(grade.winbox, "is_enabled", return_value=False),
                  patch.object(grade, "package", return_value=("game", "")),
                  patch.object(grade, "play_all"),
                  patch.object(grade, "score", side_effect=deferred),
                  patch.object(sol_client, "publish") as publish,
                  patch.dict(os.environ, VERIFIER_LOGS=str(logs), HARBOR_STAGE_C_BROKER="1")):
                grade.grade([], checks, False)
                self.assertEqual(publish.call_args.args[0], logs / "judge_requests.json")
                self.assertEqual(json.loads((logs / "status.json").read_bytes())["status"], "pending")
                self.assertFalse(list(logs.glob("reward.*")))
                self.assertFalse((grade.ARTIFACTS / "score.json").exists())

    def test_formal_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "logs/judge_requests.json"
            image = root / "image.png"
            image.write_bytes(b"unit image")
            items = json.loads((KIT / "template/tests/rubric.json").read_bytes())
            items[0].update(weight=2, criterion_type="Subjective")
            play = root / "plays/one/play.json"
            play.parent.mkdir(parents=True)
            play.write_text('{"name":"one","ended":"ok","seconds":1}')
            checks = SimpleNamespace(PLAYS=[dict(name="one")], CHECKS={
                "R01": lambda _: visual_judge.evaluate(items[0], [(0, image)], root),
                "R02": lambda _: (1, "yes"), "R03": lambda _: (1, "penalty")})
            with patch.dict(os.environ, HARBOR_JUDGE_REQUESTS_PATH=str(path), SOL_RUNNER_CONFIG="invalid"), \
                    patch.object(grade, "judge_budget", return_value={"R01"}), \
                    patch.object(sol_client, "invoke", side_effect=AssertionError):
                pending = []
                reward, rows = grade.score(items, checks, root, pending=pending)
                self.assertIsNone(reward)
                self.assertEqual(rows[-1]["satisfaction"], 0)
                sol_client.publish(sol_client.broker_path(), rows, pending, check_time=lambda: None)
            self.assertFalse((path.parent / "reward.json").exists())
            manifest = json.loads(path.read_bytes())
            self.assertEqual(manifest["deterministic_subscores"], {"R02": 1, "R03": 1})
            self.assertEqual(manifest["reducer"]["deterministic_weights"], {"R02": 10, "R03": -7})
            q, = manifest["questions"]
            self.assertEqual((q["judge_model"], q["repeats"], q["settings"]["aggregation"], manifest["reducer"]["max_spread"]),
                             ("gpt-6.1-sol@azure", 3, "sol_median", .25))
            self.assertEqual(q["settings"]["allowed_scores"], [0., .25, .5, .75, 1.])
            ref, = q["media"]
            self.assertEqual(ref["sha256"], hashlib.sha256(image.read_bytes()).hexdigest())
            self.assertEqual((path.parent / ref["path"]).read_bytes(), image.read_bytes())
            if os.getenv("LAB_BROKER_CHECKS"):
                from app.factory.terminal_runner import judge_broker
                parsed = judge_broker.JudgeRequestsManifest.model_validate_json(path.read_bytes())
                value, _ = judge_broker.reduce_results(parsed, {}, {"R01": ["0.5", "0.75", "0.5"]})
                self.assertEqual(value, grade.total(items, {"R01": .5, "R02": 1, "R03": 1}))
                with self.assertRaisesRegex(ValueError, "spread"):
                    judge_broker.reduce_results(parsed, {}, {"R01": ["0", "0", "1"]})
            path.unlink()
            with patch.object(grade, "time_left", side_effect=[1, grade.DeadlineError("expired")]):
                with self.assertRaises(grade.DeadlineError):
                    sol_client.publish(path, rows, pending, check_time=grade.time_left)
            self.assertFalse(path.exists())
            pending[0].images[0] = b"changed"
            with self.assertRaisesRegex(ValueError, "digest"):
                sol_client.publish(path, rows, pending, check_time=lambda: None)
            self.assertFalse(path.exists())
