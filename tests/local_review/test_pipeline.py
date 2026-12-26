"""Offline tests for the desktop review workflow."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "task-from-game" / "review")
)
from campaign import Campaign
from critique import review_gemini, review_pair, video_parts
from desk import prepare
from local_runner import WindowsKit, copy
from provider_files import GEMINI, OPENAI, frame_files, video_file
from records import ASSETS, digest, file_digest, read, save
from review import load


def put(folder, name, data):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf8")


def project(path, role):
    put(path, "UEGame.uproject", role)
    return path


def campaign(tmp, mode="T2", single=False):
    root = tmp / "local"
    root.mkdir(parents=True)
    cfg = read(ASSETS / "campaign.json")
    cfg["python"] = str(tmp / "kit/python.exe")
    for k in ("kit", "task", "starter", "game"):
        cfg[k] = str(tmp / k)
        (tmp / k).mkdir()
    project(tmp / "starter", "starter")
    for idx, t in enumerate(cfg["controls"]):
        t["path"] = str(project(tmp / f"case{idx}", t["role"]))
    old = tmp / "task/package"
    project(old / "solution/project", "reference")
    put(old, "tests/rubric.json", "[]")
    put(old, "tests/grader/checks.py", "pass")
    put(old, "instruction.md", "Keep the cargo supported.")
    put(old, "environment/inputs/file.txt", "public")
    cfg["mode"] = mode
    cfg["solvers"] = [
        {
            "model": "gpt-fixture",
            "harness_version": "1",
            "attempts": 1 if single else 4,
            "saved_runs": [],
        }
    ]
    if not single:
        cfg["solvers"].append(
            {
                "model": "claude-fixture",
                "harness_version": "2",
                "attempts": 4,
                "saved_runs": [],
            }
        )
        cfg["fresh_check"] = True
    cfg.update(
        reviewer="operator",
        task_id="harbor-test",
        gpt="gpt-test",
        gemini="gemini-test",
        author_model="example",
    )
    save(root / "campaign.json", cfg)
    return Campaign(root, Fixture)


class Fixture(WindowsKit):
    def __init__(self, *args):
        super().__init__(*args)
        self.solves = []
        self.grades = []

    def solve(self, out, entry, name):
        self.solves.append(name)
        project(out / "project", name)
        save(out / "run.json", entry)
        return {"elapsed_ms": 100}

    def grade(self, out, package, source, baseline=False):
        role = (source / "UEGame.uproject").read_text() if source else "noop"
        self.grades.append(role)
        put(out, "artifacts/plays/cargo/window/window.webm", role)
        score = (
            1
            if role in ("golden", "reference", "alternative")
            else 0
            if role in ("noop", "starter")
            else 0.4
        )
        return {"score": score, "items": []}

    def author(self, out, base, feedback):
        assert len(feedback["human"]) == 8
        save(out / "feedback.json", feedback)
        copy(base / "project", out / "project")
        project(out / "project", "golden")
        put(out, "checks.py", "pass")
        put(out, "rubric.json", "[]")
        return {"changed": True}

    def export(self, out, package):
        with ZipFile(out / "task.zip", "x") as z:
            for rel in (
                "instruction.md",
                "tests/rubric.json",
                "solution/project/UEGame.uproject",
            ):
                z.write(package / rel, "harbor-test/" + rel)
        return {"sha256": file_digest(out / "task.zip")}


def execute(c, stage):
    return c.execute(stage, digest(c.plan(stage)))


def human(c):
    path = c.root / c.result("playlist")["snapshot"]
    playlist = read(c.folder("playlist") / "playlist.json")
    rows, _ = load(path)
    _, append, _ = prepare(path, rows, playlist, "operator", False)
    for i, item in enumerate(playlist):
        if "development" in item["evidence"]:
            append({"clip": i, "at": 0, "note": "cargo slides", "choice": "works"})
    prepare(path, rows, playlist, "operator", False, finalize=True)


def reviews(out, config, video, context):
    ready = "golden-2" in str(video)
    return {
        provider: {
            "coverage_complete": True,
            "game_ready": ready,
            "verifier_ready": ready,
            "findings": [],
            "evidence": "frame 1",
            "limitations": "synthetic",
        }
        for provider in ("gpt", "gemini")
    }


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    @patch("campaign.review_pair", side_effect=reviews)
    def test_campaign(self, review):
        c = campaign(self.tmp)
        execute(c, "discover")
        self.assertEqual(len(c.kit.solves), 8)
        self.assertEqual(len(c.kit.grades), 9)
        # Re-open from disk and verify no duplicate invocation.
        c = Campaign(c.root, Fixture)
        execute(c, "discover")
        self.assertEqual(c.kit.solves, [])
        with self.assertRaises(ValueError):
            c.plan("refine")
        with self.assertRaises(ValueError):
            c.scores()
        human(c)
        self.assertEqual(len(c.scores()["build-development-1-1"]), 1)
        proposal = execute(c, "refine")
        self.assertTrue(proposal["ready_for_human"])
        self.assertEqual(review.call_count, 2)
        self.assertTrue(
            all("golden-" in str(call.args[2]) for call in review.call_args_list)
        )
        self.assertEqual(
            read(c.folder("golden-1") / "feedback.json")["independent"], []
        )
        matrix = execute(c, "matrix")
        self.assertEqual(len(matrix["rows"]), 17)
        self.assertEqual(matrix["failed_controls"], [])
        self.assertEqual(matrix["second_golden"]["score"], 1)
        self.assertEqual(len(c.scores()["build-development-1-1"]), 2)
        self.assertEqual(execute(c, "export")["smoke"], [0.4, 0.4])
        self.assertEqual(len(c.kit.solves), 2)
        put(c.folder("export"), "task.zip", "changed")
        with self.assertRaises(ValueError):
            c.result("export")

    def test_saved_run_reused_only_once(self):
        c = campaign(self.tmp)
        source = c.kit.task / "runs/astra"
        project(source / "built/project", "first")
        save(
            source / "run.json",
            {
                "model": "gpt-fixture",
                "thinking": "xhigh",
                "run_in": "codex 1",
                "timed_out": False,
                "exit_code": 0,
                "handed_back": True,
                "minutes": 1,
            },
        )
        save(source / "made_from.json", {"inputs": "matching"})
        c.cfg["solvers"][0]["saved_runs"] = ["astra"]
        put(c.root, "campaign.json", json.dumps(c.cfg))
        c = Campaign(c.root, Fixture)

        def stamp(argv, *args):
            save(argv[-1] / "made_from.json", {"inputs": "matching"})

        with patch.object(c.kit, "check"), patch("local_runner.run", side_effect=stamp):
            self.assertEqual(len(c.plan("discover")["planned_solver_runs"]), 7)
            execute(c, "discover")
            execute(c, "discover")
        self.assertEqual(len(c.kit.solves), 7)
        self.assertNotIn("development-1-1", c.kit.solves)
        c.cfg["solvers"][1]["saved_runs"] = ["ASTRA"]
        put(c.root, "campaign.json", json.dumps(c.cfg))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            Campaign(c.root, Fixture)

    def test_saved_run_changed_inputs(self):
        c = campaign(self.tmp)
        source = c.kit.task / "runs/astra"
        source.mkdir(parents=True)
        save(source / "made_from.json", {"inputs": "old"})
        c.cfg["solvers"][0]["saved_runs"] = ["astra"]
        put(c.root, "campaign.json", json.dumps(c.cfg))
        c = Campaign(c.root, Fixture)

        def stamp(argv, *args):
            save(argv[-1] / "made_from.json", {"inputs": "new"})

        with (
            patch.object(c.kit, "check"),
            patch("local_runner.run", side_effect=stamp),
            self.assertRaisesRegex(ValueError, "different inputs"),
        ):
            execute(c, "discover")
        self.assertFalse(c.kit.solves)

    def test_single_and_repair(self):
        for mode in ("T2", "T3"):
            with self.subTest(mode=mode):
                c = campaign(self.tmp / mode, mode, single=True)
                execute(c, "discover")
                self.assertEqual(len(c.kit.solves), 1)
                self.assertEqual("starter" in c.kit.grades, mode == "T3")

    def test_failed_dispatch_holds(self):
        c = campaign(self.tmp)
        with (
            patch.object(c.kit, "solve", side_effect=RuntimeError("interrupted")),
            self.assertRaises(RuntimeError),
        ):
            execute(c, "discover")
        with self.assertRaisesRegex(ValueError, "unsettled"):
            execute(c, "discover")
        self.assertFalse(c.kit.solves)

    def test_policy_and_approval(self):
        c = campaign(self.tmp)
        with self.assertRaises(ValueError):
            c.execute("discover", "wrong")
        self.assertFalse(c.jobs.exists())

    @patch("campaign.review_pair", side_effect=reviews)
    def test_optional_initial_qa(self, review):
        c = campaign(self.tmp)
        cfg = {**c.cfg, "initial_auto_qa": True}
        put(c.root, "campaign.json", json.dumps(cfg))
        opted = Campaign(c.root, Fixture)
        execute(opted, "discover")
        human(opted)
        review.assert_not_called()
        execute(opted, "refine")
        self.assertEqual(review.call_count, 11)

    @patch("campaign.review_pair", side_effect=reviews)
    def test_human_only_discovery(self, review):
        c = campaign(self.tmp)
        cfg = {
            **c.cfg,
            "gpt": None,
            "gemini": None,
            "author_model": None,
        }
        put(c.root, "campaign.json", json.dumps(cfg))
        with patch.dict(os.environ, {}, clear=True):
            c = Campaign(c.root, Fixture)
            execute(c, "discover")
            human(c)
            self.assertEqual(len(c.journal()), 8)
            review.assert_not_called()
            with patch.dict(
                os.environ,
                HARBOR_GPT="gpt",
                HARBOR_GEMINI="gemini",
                HARBOR_AUTHOR_MODEL="author",
            ):
                execute(c, "refine")
            self.assertEqual(review.call_count, 2)

    def test_binary_video_limit_ignores_prompt_size(self):
        path = self.tmp / "source.mp4"
        path.write_bytes(bytes(8000))
        with patch("critique.MAX_GEMINI_FILE_BYTES", 8000):
            prompt = "test" * 5000
            self.assertEqual(
                list(video_parts(path, prompt, 3, True, self.tmp)),
                [(path, prompt, 0.0, 3)],
            )

    def test_partial_frame_upload_cleanup(self):
        deleted = []

        def send(host, method, path, headers, body=None):
            if method == "DELETE":
                deleted.append(path)
                return {"deleted": True}
            if b"bad-frame" in body:
                raise ValueError("upload failed")
            return {"id": "file-good"}

        with (
            patch("provider_files.request", side_effect=send),
            self.assertRaisesRegex(ValueError, "upload failed"),
            frame_files({}, [b"bad-frame", b"good-frame"]),
        ):
            self.fail("partial sample sent to GPT")
        self.assertEqual(deleted, ["/v1/files/file-good"])

    def test_gemini_rejects_foreign_upload_destination(self):
        path = self.tmp / "private.mp4"
        path.write_bytes(b"private")
        with patch(
            "provider_files.request", return_value="https://example.org/upload"
        ) as send:
            with (
                self.assertRaisesRegex(ValueError, "endpoint"),
                video_file({}, path, "video/mp4"),
            ):
                self.fail("unexpected upload")
            send.assert_called_once()

    def test_failed_video_processing_cleanup(self):
        path = self.tmp / "video.mp4"
        path.write_bytes(b"clip")
        with (
            patch(
                "provider_files.request",
                side_effect=[
                    "https://" + GEMINI + "/upload",
                    {"file": {"name": "files/abc", "state": "FAILED"}},
                    {},
                ],
            ) as send,
            self.assertRaisesRegex(ValueError, "unavailable"),
            video_file({}, path, "video/mp4"),
        ):
            self.fail("failed file sent to Gemini")
        self.assertEqual(
            send.call_args.args, (GEMINI, "DELETE", "/v1beta/files/abc", {})
        )

    def test_cleanup_failure_keeps_review_error(self):
        with (
            patch(
                "provider_files.request",
                side_effect=[{"id": "file-test"}, OSError("secret")],
            ),
            patch("sys.stderr") as err,
        ):
            with (
                self.assertRaisesRegex(ValueError, "review failed"),
                frame_files({}, [b"jpeg"]),
            ):
                raise ValueError("review failed")
            self.assertIn("/v1/files/file-test", str(err.write.call_args_list))
            self.assertNotIn("secret", str(err.write.call_args_list))

    def test_review_parts_preserve_original_timeline(self):
        path = self.tmp / "source.webm"
        path.write_bytes(bytes(350000))

        def fake_encode(cmd, **_kwargs):
            Path(cmd[-1]).write_bytes(b"small")

        def fake_review(provider, model, prompt, frames, clip, max_tokens):
            report = reviews(None, None, path, {})[provider]
            report["findings"] = [{"time_seconds": 0.25}]
            report["coverage_complete"] = "0.000000 to" in prompt
            return {"report": report, "response_id": str(uuid4())}

        with (
            patch("critique.MAX_GEMINI_FILE_BYTES", 300000),
            patch("critique.subprocess.run", side_effect=fake_encode),
            patch("critique.probe_video", return_value=(1.5, True)),
            patch("critique.critique", side_effect=fake_review),
        ):
            receipt = review_gemini(self.tmp, "model", "review", path, 1000, 3, True)
        self.assertEqual(
            [f["time_seconds"] for f in receipt["report"]["findings"]], [0.25, 1.75]
        )
        self.assertFalse(receipt["report"]["coverage_complete"])
        self.assertEqual(path.stat().st_size, 350000)
        self.assertEqual(read(self.tmp / "gemini-part-1.json")["media"]["end"], 3)

    def test_authoring_providers(self):
        path = self.tmp / "a.webm"
        path.write_bytes(bytes(12_000_001))

        deleted = []
        uri = "https://" + GEMINI + "/v1beta/files/movie"

        def provider(host, method, route, headers, body=None, *, start=False):
            if method == "DELETE":
                deleted.append((host, route))
                return {"deleted": True}
            if host == OPENAI and route == "/v1/files":
                self.assertTrue(
                    headers["Content-Type"].startswith("multipart/form-data; boundary=")
                )
                self.assertIn(b'name="purpose"\r\n\r\nvision\r\n', body)
                self.assertIn(b'name="expires_after[seconds]"\r\n\r\n3600\r\n', body)
                image = body.split(b"Content-Type: image/jpeg\r\n\r\n")[1].split(
                    b"\r\n--"
                )[0]
                self.assertIn(image, [b"\xff\xd8x", b"\xff\xd8y"])
                return {"id": "file-" + chr(image[-1])}
            if start:
                self.assertEqual((host, route), (GEMINI, "/upload/v1beta/files"))
                self.assertEqual(
                    headers["X-Goog-Upload-Header-Content-Length"], "12000001"
                )
                return "https://" + GEMINI + "/upload?session=test"
            if route == "/upload?session=test":
                self.assertEqual(headers["Content-Length"], "12000001")
                self.assertNotIn("x-goog-api-key", headers)
                self.assertEqual(body.name, str(path))
                self.assertEqual(body.read(3), bytes(3))
                return {"file": {"name": "files/movie", "state": "PROCESSING"}}
            if method == "GET":
                self.assertEqual(route, "/v1beta/files/movie")
                return {"name": "files/movie", "uri": uri, "state": "ACTIVE"}
            self.assertLess(len(body), 10000)
            body = json.loads(body)
            data = json.dumps(reviews(None, None, path, {})["gpt"])
            if host == "api.openai.com":
                self.assertFalse(body["store"])
                self.assertEqual(
                    body["input"][0]["content"][1:],
                    [
                        {"type": "input_image", "file_id": "file-x"},
                        {"type": "input_image", "file_id": "file-y"},
                    ],
                )
                return {
                    "status": "completed",
                    "id": "g",
                    "model": "gpt",
                    "output": [{"content": [{"type": "output_text", "text": data}]}],
                }
            self.assertEqual(
                body["contents"][0]["parts"][0],
                {"file_data": {"mime_type": "video/webm", "file_uri": uri}},
            )
            return {
                "responseId": "r",
                "modelVersion": "gemini",
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": data}]}}
                ],
            }

        cfg = {"gpt": "gpt", "gemini": "gemini", "review_tokens": 100, "frames": 2}
        with (
            patch.dict(os.environ, OPENAI_API_KEY="fixture", GEMINI_API_KEY="fixture"),
            patch("provider_files.request", side_effect=provider),
            patch("provider_files.time.sleep"),
            patch(
                "critique.sample", return_value=([b"\xff\xd8x", b"\xff\xd8y"], 1, True)
            ),
        ):
            pair = review_pair(self.tmp, cfg, path, {"scenario": "cargo"})
        self.assertEqual(set(pair), {"gpt", "gemini"})
        self.assertCountEqual(
            deleted,
            [
                (OPENAI, "/v1/files/file-x"),
                (OPENAI, "/v1/files/file-y"),
                (GEMINI, "/v1beta/files/movie"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
