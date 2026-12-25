"""Baked runner selectors, buyer rejection and frozen compatibility."""
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
import unittest
import zipfile

KIT = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path.insert(0, str(KIT))
import audit_package
import export_lab_package
from runner_preflight import runner_environment


class Matrix(unittest.TestCase):
    def test_linux_profiles(self):
        env = dict(os="linux", gpu_types=["a100", "l4", "t4"], cpus=8, memory_mb=32768, storage_mb=204800)
        for profile, version in (("ue5", "5.8.x"), ("unity", "6000.3.x"), ("godot", "4.7.x")):
            for target in (("pc",) if profile == "ue5" else ("pc", "android")):
                with self.subTest(profile=profile, target=target):
                    self.assertEqual(runner_environment(profile, version, target, env),
                                     dict(env, network_mode="no-network", gpus=1))
        for key, value in (("cpus", 9), ("memory_mb", 32769), ("storage_mb", 204801),
                           ("memory_mb", 65536), ("gpu_types", ["h100"])):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                runner_environment("ue5", "5.8.x", "pc", dict(env, **{key: value}))

    def test_unavailable_selectors(self):
        for profile, version, os, target in (("ue5", "5.8.4", "linux", "android"),
                                             ("ue5", "5.8.x", "linux", "android"),
                                             ("ue5", "5.8.4", "windows", "android"),
                                             ("ue5", "5.8.2", "windows", "pc"),
                                             ("ue5", "5.9.x", "linux", "pc"),
                                             ("unity", "6000.3.x", "windows", "pc"),
                                             ("godot", "4.7.x", "linux", "ios"),
                                             ("other", "4.7.x", "linux", "pc")):
            with self.subTest(profile=profile, version=version, os=os, target=target):
                with self.assertRaisesRegex(ValueError, r"Options: .*5.8.4 linux android .*pending"):
                    runner_environment(profile, version, target, {"os": os})


class Buyer(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "task"
        self.out = self.root.with_suffix(".zip")
        shutil.copytree(KIT / "template", self.root)
        self.path = self.root / "task.toml"
        self.source = self.path.read_text(encoding="utf8").replace("FILL", "demo").replace(
            "minutes = 0", "minutes = 90").replace("43200", "28800")
        self.path.write_text(self.source, encoding="utf8")

    def findings(self):
        return [f for f in audit_package.audit_package(self.root, check_video=False)["findings"]
                if f["code"] == "unsupported_runner"]

    def reject(self):
        self.assertTrue(self.findings())
        with self.assertRaises(ValueError):
            export_lab_package.export(self.root, self.out, preserve_grader=True, ue_version="5.8.4")
        self.assertFalse(self.out.exists())

    def test_buyer_rejections(self):
        for original, replacement in (
            ("5.8.4", "5.9.1"), ("unreal-engine", "godot"), ("windows", "linux"),
            ("cpus = 8", "cpus = 17"), ("32768", "57345"), ("65536", "307201"),
            ("gpus = 1", "gpus = 0"), ("gpus = 1", "gpus = true"),
            ("gpus = 1", 'gpu_types = ["l4", "a100"]'), ("gpus = 1", "gpu_types = []"),
            ("[metadata]", '[metadata]\ntarget_platform = "android"'),
            ("[metadata]", '[metadata]\nengine_version = "5.9.1"'),
            ("[agent]", '[metadata.lab]\nwindows_image_family = "custom"\n[agent]'),
            ("[environment]", '[verifier.environment]\ngpu_types = ["a100"]\n[environment]'),
            ("[environment]", '[verifier.environment]\ndocker_image = "custom"\n[environment]'),
            ("[environment]", '[environment]\ndocker_image = "custom"'),
            ("[environment]", '[environment]\nrequired_tools = ["extra-sdk"]'),
            ("[environment]", '[environment]\nnetwork_mode = "public"'),
        ):
            with self.subTest(replacement=replacement):
                self.path.write_text(self.source.replace(original, replacement), encoding="utf8")
                self.reject()

    def test_host_ram_only_for_frozen_export(self):
        original = self.source.replace("memory_mb = 32768", "memory_mb = 65536")
        self.path.write_text(original, encoding="utf8")
        self.assertIn("57344", str(self.findings()))
        with self.assertRaisesRegex(ValueError, "memory_mb.*57344"):
            export_lab_package.export(self.root, self.out)
        export_lab_package.export(self.root, self.out, preserve_grader=True)
        with zipfile.ZipFile(self.out) as archive:
            task = tomllib.loads(archive.read("demo/task.toml").decode())
            for role in (task, task["verifier"]):
                self.assertEqual(role["environment"]["memory_mb"], 57344)
        self.assertEqual(self.path.read_text(encoding="utf8"), original)

    def test_nested_image_overrides(self):
        for entry in ('docker_image = "custom"', 'jobs = [[{docker_image = "custom"}]]'):
            with self.subTest(entry=entry):
                self.path.write_text(self.source + '\n[[metadata.steps]]\n' + entry, encoding="utf8")
                self.assertIn("docker_image", str(self.findings()))
                for frozen in (False, True):
                    with self.assertRaisesRegex(ValueError, "docker_image"):
                        export_lab_package.export(self.root, self.out, preserve_grader=frozen)

    def test_conflicting_project(self):
        (self.root / "environment/inputs/Game.uproject").write_text('{"EngineAssociation": "5.9"}')
        self.reject()

    def test_setup_files(self):
        for name in ("install.ps1", "compose.yaml", "Dockerfile"):
            with self.subTest(name=name):
                path = self.root / "environment" / name
                path.write_text("FROM scratch\nRUN install other-sdk\n")
                self.reject()
                path.unlink()

    def test_reject_mcp_servers(self):
        mcp_block = (
            '\n[[environment.mcp_servers]]\nname = "unreal"\ntransport = "stdio"\n'
            'command = "C:\\\\ProgramData\\\\AgentRemotes\\\\mcp\\\\unreal\\\\launch.cmd"\nargs = []\n'
            '\n[[environment.mcp_servers]]\nname = "node-repl"\ntransport = "stdio"\n'
            'command = "C:\\\\ProgramData\\\\AgentRemotes\\\\mcp\\\\node-repl\\\\launch.cmd"\nargs = []\n'
        )
        self.path.write_text(self.source + mcp_block, encoding="utf8")
        findings = self.findings()
        self.assertTrue(findings)
        self.assertIn("[[environment.mcp_servers]]", findings[0]["message"])
        self.assertIn("not installed on the runner image", findings[0]["message"])
        for frozen in (False, True):
            with self.subTest(preserve_grader=frozen):
                with self.assertRaisesRegex(ValueError, r"remove \[\[environment\.mcp_servers\]\]"):
                    export_lab_package.export(self.root, self.out, preserve_grader=frozen, ue_version="5.8.4")
                self.assertFalse(self.out.exists())

    def test_frozen_placeholder_and_gpu_preferences(self):
        self.path.write_text(self.source + '\ndocker_image = "scratch"\ngpu_types = ["t4", "l4"]\n', encoding="utf8")
        dep = self.root / "environment/inputs/library.py"
        dep.write_bytes(b"# offline dependency\r\n")
        self.assertFalse(self.findings())
        export_lab_package.export(self.root, self.out, preserve_grader=True)
        with zipfile.ZipFile(self.out) as archive:
            self.assertEqual(archive.read("demo/environment/inputs/library.py"), dep.read_bytes())
            task = tomllib.loads(archive.read("demo/task.toml").decode())
            for role in (task, task["verifier"]):
                self.assertEqual(role["environment"]["gpu_types"], ["t4", "l4"])
                self.assertNotIn("docker_image", role["environment"])
