import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game"))
import run_audit as audit
import run_model


class Audit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "work"
        self.task = self.root / "games" / "Example-task" / "first"
        self.original = self.root / "games" / "Example"
        self.package = self.task / "package"
        self.out = self.task / "runs" / "sample"
        self.log = self.out / "run.jsonl"
        self.clean = self.root / "clean"
        self.inputs = self.package / "environment" / "inputs"
        self.ref = self.package / "solution" / "project"
        self.export = self.out / "built" / "project"
        for d in (self.clean / "sessions", self.inputs, self.ref, self.export, self.work):
            d.mkdir(parents=True)
        self.paths = audit.roots(self.task, self.original, [self.root / "Extra Copy"],
                                 self.root / "home", [], self.root / "kit")

    def scan(self, *rows):
        self.log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return audit.trace(self.log, self.paths, self.work, self.clean)

    def test_parent_listing_and_failed_attempt(self):
        events, _ = self.scan({"command": f"Get-ChildItem {self.original.parent}",
                               "aggregated_output": f"Directory: {self.original.parent}\nExample\nExample-task",
                               "exit_code": 0},
                              {"command": f"Get-Content '{self.paths['reference-copy']}/x.cpp'", "exit_code": 1})
        self.assertEqual(events[0]["action"], "listing")
        self.assertEqual(events[0]["category"], "directory discovery")
        self.assertIn("original", events[0]["locations"])
        self.assertEqual(events[-1]["locations"], ["reference-copy"])
        self.assertEqual(events[-1]["outcome"], "failed")
        self.assertEqual(events[-1]["category"], "attempted access")

    def test_relative_case_separators_and_siblings(self):
        paths = {"game": r"C:\games\Example", "clone": r"C:\games\Example-task\game"}
        hits = lambda text: list(audit.targets(text, paths, r"C:\workspace"))
        self.assertEqual(hits(r"cat ..\games\Example-task\game\data.txt"), ["clone"])
        self.assertEqual(hits(r"cat c:\\GAMES\\example\\data.txt"), ["game"])
        self.assertEqual(hits("dir C:/games/Example-v2"), [])
        for key in ("solution", "reference-copy", "checker", "trials", "private-1"):
            self.assertIn(key, audit.targets(str(self.paths[key] / "a.md"), self.paths, self.work))

    def test_images_and_session_scope(self):
        thread = "a" * 36
        for token in (thread, "b" * 36):
            file = self.clean / "sessions" / f"rollout-000-{token}.jsonl"
            file.write_text(json.dumps({"type": "response_item", "payload": {"type": "function_call",
                "name": "view_image", "arguments": json.dumps({"path": str(self.ref / "answer.png")})}}))
        events, gaps = self.scan({"type": "thread.started", "thread_id": thread},
                                 {"item": {"tool": "view_image", "id": "test"}})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["locations"], ["solution"])
        self.assertEqual(events[0]["filename_hints"], ["answer.png"])
        self.assertTrue(gaps)

    def test_claude_image(self):
        events, _ = self.scan({"message": {"content": [{"type": "tool_use", "name": "Read",
                               "id": "r", "input": {"file_path": str(self.original / "hero.jpg")}}]}},
                              {"message": {"content": [{"type": "tool_result", "tool_use_id": "r",
                                                         "content": "not copied"}]}})
        self.assertEqual(events[0]["action"], "image")
        self.assertEqual(events[0]["outcome"], "completed")
        self.assertEqual(events[0]["category"], "possible access with returned content")
        self.assertNotIn("not copied", str(events))

    def test_private_fragments_and_excluded_inputs(self):
        def code(prefix):
            return "\n".join(f"int {prefix}{i} = playerHealth + {i};" for i in range(90))
        public, private = code("demo"), code("private")
        (self.inputs / "starter.cpp").write_text(public)
        (self.ref / "game.cpp").write_text(public + "\n" + private)
        (self.export / "copy.cpp").write_text(public)
        self.assertFalse(audit.compare(self.package, self.export, set()))
        (self.export / "copy.cpp").write_text("/* unrelated */\n" + private)
        self.assertTrue(audit.compare(self.package, self.export, set()))
        (self.export / "copy.cpp").write_text(public + "\n" + private)
        self.assertTrue(audit.compare(self.package, self.export, set())[0]["identical_tokens"])

    def test_partial_log_and_failed_scan(self):
        self.log.write_text("{")
        with patch.object(audit, "compare", side_effect=OSError):
            data = audit.report(self.out, self.package, self.paths, self.work, self.clean)
        self.assertTrue(any("Unreadable event" in gap for gap in data["gaps"]))
        self.assertTrue(any("Source review incomplete" in gap for gap in data["gaps"]))
        self.assertIn("No usable trajectory events.", data["gaps"])
        self.assertIsNone(data["confirmed_leakage"])
        self.assertEqual(self.log.read_text(), "{")

    def test_mock_launcher(self):
        (self.package / "instruction.md").write_text("build it")
        args = ["run_model.py", "--task", str(self.task), "--game", str(self.original),
                "--model", "mock", "--run", "mock", "--private-root", str(self.root / "Extra Copy")]
        def simulate(cmd, **kwargs):
            kwargs["stdout"].write(json.dumps({"command": f"cat '{self.root}/Extra Copy/demo.cpp'",
                                                "exit_code": 0}).encode())
            return fake
        with patch.object(sys, "argv", args), patch.object(run_model, "WORK", self.work), \
             patch.object(run_model, "MUST_NOT_EXIST", ()), patch.object(run_model, "CODEX_HOME", self.clean), \
             patch.object(run_model, "find", return_value="fake"), patch.object(run_model.subprocess, "run") as run, \
             patch.object(run_model.subprocess, "Popen", side_effect=simulate) as fake:
            run.return_value.returncode = fake.returncode = 0
            run.return_value.stdout = "fake"
            out = self.out.parent / "mock"
            def mock_command(cmd, **kwargs):
                if "--stamp" in cmd:
                    out.mkdir()
                return run.return_value
            run.side_effect = mock_command
            self.assertEqual(run_model.main(), 0)
        self.assertIn("private-1", json.loads((out / "contamination.json").read_text())["events"][0]["locations"])
        self.assertEqual(json.loads((out / "run.json").read_text())["contamination_review"]["status"], "review required")

    def test_symlinked_private_roots(self):
        if os.name == "nt":
            self.skipTest("POSIX symlink test")
        real_base = (self.root / "real_store").resolve()
        real_extra = real_base / "Extra Copy"
        real_extra.mkdir(parents=True)
        link_base = self.root / "linked_store"
        os.symlink(real_base, link_base)
        link_extra = link_base / "Extra Copy"
        resolved_paths = {"private-1": real_extra}
        raw_paths = {"private-1": link_extra}
        self.assertEqual(list(audit.targets(f"cat '{link_extra}/demo.cpp'", resolved_paths, self.work)), ["private-1"])
        self.assertEqual(list(audit.targets(f"cat {link_extra}/demo.cpp", resolved_paths, self.work)), ["private-1"])
        self.assertEqual(list(audit.targets(f"cat '{real_extra}/demo.cpp'", raw_paths, self.work)), ["private-1"])


if __name__ == "__main__":
    unittest.main()
