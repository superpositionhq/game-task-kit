"""Unit tests for the pre-submission package audit CLI (audit_package.py)."""
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

TOOLS_DIR = Path(__file__).resolve().parents[1] / "task-from-game"
sys.path.insert(0, str(TOOLS_DIR))

import audit_package as ap

# Constructed dynamically so synthetic leak fixtures never embed literal home-path prefixes in repo source.
_MAC_HOME = "/" + "Users" + "/exampleuser"
_LINUX_HOME = "/" + "home" + "/exampleuser"
_WIN_HOME = "C:" + "\\" + "Users" + "\\" + "exampleuser"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _make_png(chunks: list[tuple[bytes, bytes]] | None = None) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    parts = [sig, _png_chunk(b"IHDR", ihdr)]
    for ctype, data in (chunks or []):
        parts.append(_png_chunk(ctype, data))
    parts.append(_png_chunk(b"IDAT", idat))
    parts.append(_png_chunk(b"IEND", b""))
    return b"".join(parts)


def _write_clean_package(root: Path) -> None:
    """Create a minimal, clean task package that passes every audit check."""
    (root / "environment/inputs/assets/starter").mkdir(parents=True, exist_ok=True)
    (root / "tests/grader").mkdir(parents=True, exist_ok=True)
    (root / "evidence/records/reference").mkdir(parents=True, exist_ok=True)

    (root / "environment/inputs/assets/starter/Demo.uproject").write_text(
        json.dumps({"FileVersion": 3, "EngineAssociation": "5.8"}),
        encoding="utf-8",
    )
    (root / "environment/inputs/preview.png").write_bytes(
        _make_png([(b"tEXt", b"Software\x00ImageTool")])
    )
    (root / "environment/inputs/crate.fbx").write_bytes(
        b"; FBX 7.4.0 project file\nRelativeFilename: \"textures/crate.png\"\n"
    )
    (root / "instruction.md").write_text(
        "# Task Brief\n\nFix crate physics. The wooden crate has weight 50 kg and slides on ice.\n",
        encoding="utf-8",
    )
    (root / "task.toml").write_text(
        'version = "1.3"\n'
        'artifacts = ["/workspace/exports"]\n\n'
        "[metadata]\n"
        'task_id = "DEMO-001"\n'
        'task_version = "1.0.0"\n'
        'category = "unreal-engine"\n'
        'ue_version = "5.8.4"\n'
        'development_type = "T3"\n'
        "expert_time_minutes = 120\n"
        'starter_project = "environment/inputs/assets/starter/Demo.uproject"\n\n'
        "[agent]\n"
        "timeout_sec = 43200.0\n\n"
        "[verifier]\n"
        "timeout_sec = 18000.0\n"
        "[environment]\nos = \"windows\"\ncpus = 8\nmemory_mb = 32768\nstorage_mb = 65536\ngpus = 1\n",
        encoding="utf-8",
    )
    (root / "tests/test.bat").write_text(
        "@echo off\r\n"
        "setlocal\r\n"
        "for %%F in (reward.json reward.txt score.json status.json) do (\r\n"
        '  if exist "C:\\logs\\verifier\\%%F" del /q "C:\\logs\\verifier\\%%F"\r\n'
        ")\r\n"
        '"%~dp0python\\python.exe" -I -X utf8 "%~dp0grader\\grade.py"\r\n'
        "set RC=%ERRORLEVEL%\r\n"
        'if "%RC%"=="0" if exist "C:\\logs\\verifier\\reward.json" exit /b 0\r\n'
        "for %%F in (reward.json reward.txt score.json status.json) do (\r\n"
        '  if exist "C:\\logs\\verifier\\%%F" del /q "C:\\logs\\verifier\\%%F"\r\n'
        ")\r\n"
        "exit /b 2\r\n",
        encoding="utf-8",
    )
    (root / "tests/grader/grade.py").write_text(
        "import os\n"
        "def find_engine():\n"
        "    if os.name != 'nt':\n"
        "        return os.path.expanduser('~/ue')\n"
        "    return 'C:/UE'\n\n"
        "def compute_reward(items):\n"
        "    points = 0.0\n"
        "    maximum = 0.0\n"
        "    for item in items:\n"
        "        points += item['weight'] * item['level']\n"
        "        if item['weight'] > 0:\n"
        "            maximum += item['weight']\n"
        "    return max(0.0, points / maximum)\n",
        encoding="utf-8",
    )
    rubric = [
        {
            "id": "R01",
            "type": "gradient",
            "weight": 10,
            "description": "Verify 4 movement checks.",
            "checks": ["c1", "c2", "c3", "c4"],
            "levels": {
                "0": "0/4 checks pass",
                "0.25": "1/4 checks pass",
                "0.5": "2/4 checks pass",
                "0.75": "3/4 checks pass",
                "1": "4/4 checks pass",
            },
        },
        {
            "id": "R02",
            "type": "binary",
            "weight": -3,
            "description": "No runtime crash during replay.",
            "key": "crash",
        },
        {"id": "R03", "type": "binary", "weight": 10, "description": "A match starts."},
    ]
    (root / "tests/rubric.json").write_text(json.dumps(rubric, indent=2), encoding="utf-8")

    score_payload = json.dumps(
        {"task_id": "DEMO-001", "task_version": "1.0.0", "points": 10.0, "maximum": 10.0, "score": 1.0},
        indent=2,
    )
    score_path = root / "evidence/records/reference/score.json"
    score_path.write_text(score_payload, encoding="utf-8")
    score_sha = hashlib.sha256(score_path.read_bytes()).hexdigest()

    (root / "evidence/records/reference/reward.json").write_text(
        json.dumps({"reward": 1.0, "task_id": "DEMO-001", "task_version": "1.0.0"}),
        encoding="utf-8",
    )
    (root / "evidence/records/reference/summary.json").write_text(
        json.dumps(
            {
                "task_id": "DEMO-001",
                "task_version": "1.0.0",
                "points": 10.0,
                "maximum": 10.0,
                "score": 1.0,
                "score_file_sha256": score_sha,
            }
        ),
        encoding="utf-8",
    )
    (root / "evidence/records/reference/status.json").write_text(
        json.dumps({"status": "ok", "elapsed_s": 42.0}),
        encoding="utf-8",
    )

    instr_sha = hashlib.sha256((root / "instruction.md").read_bytes()).hexdigest()
    (root / "SHA256SUMS").write_text(f"{instr_sha}  instruction.md\n", encoding="utf-8")


def _codes(report: dict) -> set[str]:
    return {f["code"] for f in report["findings"]}


class TestAuditPackageClean(unittest.TestCase):
    def test_clean_package_passes_cli_and_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            report = ap.audit_package(pkg)
            self.assertTrue(report["ok"], report["findings"])
            self.assertEqual(report["verdict"], "PASS")
            self.assertEqual(report["summary"]["errors"], 0)

            out_json = io.StringIO()
            with mock.patch.object(sys, "stdout", out_json):
                rc = ap.main([str(pkg), "--json"])
            self.assertEqual(rc, 0)
            parsed = json.loads(out_json.getvalue())
            self.assertEqual(parsed["verdict"], "PASS")

            out_human = io.StringIO()
            with mock.patch.object(sys, "stdout", out_human):
                rc2 = ap.main([str(pkg)])
            self.assertEqual(rc2, 0)
            self.assertIn("Package audit: PASS", out_human.getvalue())


class TestGraderASTChecks(unittest.TestCase):
    def scan(self, source):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "tests/grade.py"
            path.parent.mkdir()
            path.write_text(source, encoding="utf-8")
            findings = []
            ap.check_grader_ast(root, [("tests/grade.py", path)], findings)
            return {f.code: f.severity for f in findings}

    def test_restricted_owner(self):
        args = 'args = ["zen", "--owner-pid", str(os.getpid())]\n'
        self.assertEqual(self.scan(args + "winbox.wrap_windows_cmd(args)"), {"restricted_owner_pid": "error"})
        self.assertFalse(self.scan(args + "subprocess.Popen(args)"))
        self.assertFalse(self.scan('winbox.wrap_windows_cmd(["zen"])'))

    def test_release_zen_ownership(self):
        import runpy

        package_source = runpy.run_path(str(TOOLS_DIR.parent / "tools/build_kit.py"))["package_source"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "package.py"
            legacy = 'args = ["zen",\n            "--owner-pid", str(os.getpid())]\n'
            path.write_text(legacy)
            with self.assertRaises(SystemExit):
                package_source(path)
            path.write_text(legacy + "child.terminate()\nchild.wait()\n")
            self.assertEqual(package_source(path), 'args = ["zen"]\nchild.terminate()\nchild.wait()\n')

    def test_static_hit_test(self):
        source = ('def probe():\n    hwnd = u.CreateWindowExW(0, "STATIC", "check", 0x80000000, x, y)\n'
                  '    if u.WindowFromPoint(pt) == hwnd: return True')
        self.assertEqual(self.scan(source), {"static_hit_test": "error"})
        self.assertFalse(self.scan(source.replace("0x80000000", "0x80000100")))
        self.assertFalse(self.scan(source.replace("== hwnd", "== game")))

    def test_live_status(self):
        read = '(out / "status.jsonl").read_text()'
        loop = 'while game.poll() is None:\n    '
        self.assertEqual(self.scan(loop + read), {"live_status_read": "error"})
        self.assertFalse(self.scan(loop + 'try: ' + read + '\n    except PermissionError: time.sleep(.01)'))
        self.assertFalse(self.scan(read))

    def test_capture(self):
        for call in ("u.GetDC(hwnd)", "u.PrintWindow(hwnd, dc, 0)"):
            self.assertEqual(self.scan(call), {"window_capture": "warning"})
            self.assertFalse(self.scan(call + "\nu.GetDC(None)"))

    def test_compile_without_execution(self):
        self.assertEqual(self.scan("return 1"), {"syntax_error": "error"})
        self.assertFalse(self.scan("raise RuntimeError()"))

    def test_unreadable_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_clean_package(root)
            path = (root / "evidence/records/reference/score.json").resolve()
            read = Path.read_bytes

            def guarded(file):
                if file == path:
                    raise PermissionError(13, "denied", str(path))
                return read(file)

            with mock.patch.object(Path, "read_bytes", guarded):
                result = ap.audit_package(root)
            self.assertEqual([f["code"] for f in result["findings"]], ["unreadable_file"])

    def test_read_error_is_one_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_clean_package(root)
            path = root / "tests/grader/bad.py"
            path.write_bytes(b"\xff")
            result = ap.audit_package(root)
            self.assertEqual([f["code"] for f in result["findings"]], ["unreadable_file"])


    def test_stage_floor_and_double_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "tests/grader/grade.py").write_text(
                "def score_run(stage_earned, stage_penalty, max_pts):\n"
                "    stage_net = max(0, stage_earned - stage_penalty)\n"
                "    return max(0, stage_net / max_pts)\n",
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            self.assertFalse(report["ok"])
            self.assertIn("stage_floor", _codes(report))
            self.assertIn("double_floor", _codes(report))

    def test_gated_global_rescale_expanduser_gpu_and_personal_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "tests/grader/grade.py").write_text(
                "import os\n"
                "from pathlib import Path\n\n"
                "@gated\n"
                "def check_motion(score, play_share):\n"
                "    cfg = os.path.expanduser('~/.game_cfg')\n"
                "    home_dir = Path.home()\n"
                "    gpu = 'NVIDIA L4'\n"
                f"    dev_path = '{_MAC_HOME}/dev/game'\n"
                f"    win_path = r'{_WIN_HOME}\\work'\n"
                "    score *= play_share\n"
                "    return score\n",
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("gated_decorator", codes)
            self.assertIn("global_rescale", codes)
            self.assertIn("expanduser_home", codes)
            self.assertIn("hardcoded_gpu", codes)
            self.assertIn("personal_path", codes)


class TestLauncherContract(unittest.TestCase):
    def test_missing_isolated_flag_and_missing_cleanups(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            # Lowercase -i is interactive mode, NOT isolated mode -I; also missing score/status cleanup
            (pkg / "tests/test.bat").write_text(
                "@echo off\r\n"
                'echo 0 > "C:\\logs\\verifier\\reward.txt"\r\n'
                'if exist "C:\\logs\\verifier\\reward.json" del "C:\\logs\\verifier\\reward.json"\r\n'
                '"%~dp0python\\python.exe" -i -X utf8 "%~dp0grader\\grade.py"\r\n'
                "set RC=%ERRORLEVEL%\r\n"
                'if "%RC%"=="0" exit /b 0\r\n'
                'if exist "C:\\logs\\verifier\\reward.json" del "C:\\logs\\verifier\\reward.json"\r\n'
                "exit /b 2\r\n",
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("premature_reward", codes)
            self.assertIn("missing_isolated_flag", codes)
            self.assertIn("missing_pre_cleanup", codes)
            self.assertIn("missing_fail_cleanup", codes)

    def test_errorlevel_block_launcher_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "tests/test.bat").write_text(
                "@echo off\r\n"
                'del /q "C:\\logs\\verifier\\reward.json" "C:\\logs\\verifier\\score.json" "C:\\logs\\verifier\\status.json"\r\n'
                '"%~dp0python\\python.exe" -I -X utf8 "%~dp0grader\\grade.py"\r\n'
                "if errorlevel 1 (\r\n"
                '  del /q "C:\\logs\\verifier\\*.json"\r\n'
                "  exit /b 2\r\n"
                ")\r\n"
                "exit /b 0\r\n",
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            self.assertTrue(report["ok"], report["findings"])

    def test_missing_fail_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "tests/test.bat").write_text(
                "@echo off\r\n"
                'del /q "C:\\logs\\verifier\\*.json"\r\n'
                '"%~dp0python\\python.exe" -I "%~dp0grader\\grade.py"\r\n'
                "exit /b 0\r\n",
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            self.assertIn("missing_fail_exit", _codes(report))


class TestRubricTierReachability(unittest.TestCase):
    def test_unreachable_tier_for_three_subchecks(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            rubric = [
                {
                    "id": "R01",
                    "type": "gradient",
                    "weight": 10,
                    "description": "Pass 3 audio subchecks.",
                    "checks": ["a", "b", "c"],
                    "levels": {
                        "0": "0/3 checks pass",
                        "0.25": "1/3 checks pass",
                        "0.5": "2/3 checks pass",
                        "0.75": "2.5/3 partial",
                        "1": "3/3 checks pass",
                    },
                }
            ]
            (pkg / "tests/rubric.json").write_text(json.dumps(rubric), encoding="utf-8")
            report = ap.audit_package(pkg)
            self.assertIn("unreachable_tier", _codes(report))

            # Marking 0.75 explicitly as unused resolves the unreachable_tier error
            rubric[0]["levels"]["0.75"] = "Not used (unreachable for 3 checks)"
            (pkg / "tests/rubric.json").write_text(json.dumps(rubric), encoding="utf-8")
            report2 = ap.audit_package(pkg)
            self.assertNotIn("unreachable_tier", _codes(report2))

    def test_tier_collision_and_conflicting_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            rubric = [
                {
                    "id": "R01",
                    "type": "gradient",
                    "weight": 10,
                    "description": "Verify 4 movement checks.",
                    "checks": ["c1", "c2", "c3", "c4"],
                    "levels": {
                        "0": "0/4 checks pass",
                        "0.25": "1/4 checks pass",
                        "0.5": "2/4 checks pass",
                        "0.75": "2/4 checks pass",  # collides with 0.5 and disagrees with floor(4*2/4)/4
                        "1": "4/4 checks pass",
                    },
                }
            ]
            (pkg / "tests/rubric.json").write_text(json.dumps(rubric), encoding="utf-8")
            (pkg / "tests/grader/rubric_map.json").write_text(
                json.dumps({"R01": {"checks": ["c1", "c2", "c3", "c4", "c5"]}}),
                encoding="utf-8",
            )
            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("tier_collision", codes)
            self.assertIn("conflicting_subcheck_count", codes)


class TestScoringRules(unittest.TestCase):
    def test_template_quantizes_shares(self):
        import runpy

        share = runpy.run_path(str(TOOLS_DIR / "template/tests/grader/checks.py"))["share"]
        self.assertEqual([share(n, 5) for n in range(6)], [0, 0, 0.25, 0.5, 0.75, 1])

    def test_two_positive_core_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            _write_clean_package(pkg)
            path = pkg / "tests/rubric.json"
            rows = json.loads(path.read_text())
            self.assertTrue(ap.audit_package(pkg)["ok"])
            rows[-1]["levels"] = {}
            path.write_text(json.dumps(rows))
            self.assertIn("invalid_binary_levels", _codes(ap.audit_package(pkg)))
            del rows[-1]["levels"]
            rows[-1]["weight"] = -10
            path.write_text(json.dumps(rows))
            self.assertIn("insufficient_core_items", _codes(ap.audit_package(pkg)))

    def test_saved_awards(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            _write_clean_package(pkg)
            path = pkg / "evidence/score.json"
            for record, valid in [
                ({"items": [{"id": "R01", "level": n / 4} for n in range(5)]}, True),
                ({"items": [{"id": "R01", "level": 0.6}]}, False),
                ({"items": [{"id": "R03", "level": 0.5}]}, False),
                ({"levels": {"R01": 0.75, "crash": 1}}, True),
                ({"levels": {"crash": 0.25}}, False),
                ({"levels": {"R01": 0.3}}, False),
            ]:
                with self.subTest(record=record):
                    path.write_text(json.dumps(record))
                    report = ap.audit_package(pkg)
                    self.assertEqual(report["ok"], valid, report["findings"])
                    self.assertEqual("invalid_item_level" in _codes(report), not valid)


class TestPublicLeakScanner(unittest.TestCase):
    def test_public_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            _write_clean_package(pkg)
            (pkg / "environment/inputs/GDD.md").write_text(
                "Five-tier boundaries: 0, 0.25, 0.5, 0.75, 1 for 0 to 4 hits in 10 seconds. Tolerance 5 cm."
            )
            self.assertTrue(ap.audit_package(pkg)["ok"])

    def test_instruction_text_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "instruction.md").write_text(
                "Item R01 is worth +10 points.\n"
                "See tests/grader/grade.py.\n"
                f"Reference file was at {_MAC_HOME}/project/ref.txt\n",
                encoding="utf-8",
            )
            # Re-hash SHA256SUMS so only leak errors fire
            sha = hashlib.sha256((pkg / "instruction.md").read_bytes()).hexdigest()
            (pkg / "SHA256SUMS").write_text(f"{sha}  instruction.md\n", encoding="utf-8")
            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("rubric_id_leak", codes)
            self.assertIn("weight_leak", codes)
            self.assertIn("grader_file_leak", codes)
            self.assertIn("personal_path_leak", codes)

    def test_png_text_itxt_and_fbx_binary_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            # PNG with compressed iTXt chunk containing a personal path
            itxt_payload = (
                b"SourcePath\x00"
                + b"\x01\x00"  # compressed=1, method=0 (zlib)
                + b"\x00\x00"  # empty language tag & translated keyword
                + zlib.compress(f"{_MAC_HOME}/exports/render.png".encode("utf-8"))
            )
            (pkg / "environment/inputs/preview.png").write_bytes(_make_png([(b"iTXt", itxt_payload)]))

            # Binary-style FBX embedding a Windows user path
            (pkg / "environment/inputs/crate.fbx").write_bytes(
                b"Kaydara FBX Binary  \x00\x1a\x00"
                + b"\x00\x00\x00\x00" + f"{_WIN_HOME}\\Documents\\crate_source.fbx".encode("utf-8") + b"\x00\x00"
            )
            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("png_metadata_leak", codes)
            self.assertIn("fbx_path_leak", codes)

            # Also verify uncompressed PNG tEXt chunk and ASCII FBX path leaks
            (pkg / "environment/inputs/preview.png").write_bytes(
                _make_png([(b"tEXt", b"Comment\x00Built from D:\\Projects\\secret\\Intermediate\\out.png")])
            )
            (pkg / "environment/inputs/crate.fbx").write_bytes(
                f'; FBX 7.4.0 project file\nFileName: "{_LINUX_HOME}/art/crate.fbx"\n'.encode("utf-8")
            )
            report2 = ap.audit_package(pkg)
            codes2 = _codes(report2)
            self.assertIn("png_metadata_leak", codes2)
            self.assertIn("fbx_path_leak", codes2)


class TestPackagingAndVideoReconciliation(unittest.TestCase):
    def test_toml_and_sha256sums_and_evidence_mismatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)

            # Corrupt SHA256SUMS + add missing file entry
            (pkg / "SHA256SUMS").write_text(
                "0" * 64 + "  instruction.md\n" + "1" * 64 + "  nonexistent.txt\n",
                encoding="utf-8",
            )
            # Corrupt reward.json so it disagrees with score.json
            (pkg / "evidence/records/reference/reward.json").write_text(
                json.dumps({"reward": 0.5, "task_id": "OTHER-999", "task_version": "2.0.0"}),
                encoding="utf-8",
            )
            # Mark status.json failed
            (pkg / "evidence/records/reference/status.json").write_text(
                json.dumps({"status": "failed", "unfinished_stages": ["stage2"]}),
                encoding="utf-8",
            )
            # Corrupt task.toml placeholder
            toml_text = (pkg / "task.toml").read_text(encoding="utf-8").replace("expert_time_minutes = 120", "expert_time_minutes = 0")
            (pkg / "task.toml").write_text(toml_text, encoding="utf-8")

            # Corrupt summary.json score_file_sha256
            summary_path = pkg / "evidence/records/reference/summary.json"
            summary_obj = json.loads(summary_path.read_text(encoding="utf-8"))
            summary_obj["score_file_sha256"] = "f" * 64
            summary_path.write_text(json.dumps(summary_obj), encoding="utf-8")

            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("invalid_metadata", codes)
            self.assertIn("sha256sums_mismatch", codes)
            self.assertIn("sha256sums_missing", codes)
            self.assertIn("evidence_mismatch", codes)
            self.assertIn("evidence_version_mismatch", codes)
            self.assertIn("evidence_task_id_mismatch", codes)
            self.assertIn("evidence_incomplete_status", codes)
            # Confirm summary sha256 mismatch specifically appears
            self.assertTrue(
                any("score_file_sha256" in f["message"] for f in report["findings"]),
                report["findings"],
            )

    def test_duplicate_answer_versions_and_archived_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            (pkg / "evidence/answers/v1.0.0").mkdir(parents=True)
            (pkg / "evidence/answers/v1.1.0").mkdir(parents=True)
            (pkg / "evidence/answers/v1.0.0/run.json").write_text("{}", encoding="utf-8")
            (pkg / "evidence/answers/v1.1.0/run.json").write_text("{}", encoding="utf-8")
            (pkg / "evidence/old").mkdir(parents=True)
            (pkg / "evidence/old/reward.json").write_text('{"reward": 0.8}', encoding="utf-8")

            report = ap.audit_package(pkg)
            codes = _codes(report)
            self.assertIn("duplicate_answer_version", codes)
            self.assertIn("archived_evidence", codes)

    def test_video_checks_with_mocked_ffprobe(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "pkg"
            _write_clean_package(pkg)
            video = pkg / "evidence/gameplay.mp4"
            video.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            # 1. ffprobe missing -> info finding, still ok=True
            with mock.patch("shutil.which", return_value=None):
                rep_no_bin = ap.audit_package(pkg)
            self.assertTrue(rep_no_bin["ok"])
            self.assertIn("video_unchecked", _codes(rep_no_bin))

            # 2. Valid video (>= 60s, <= 1200x675) -> ok=True
            good_out = json.dumps({"format": {"duration": "75.2"}, "streams": [{"width": 1200, "height": 675}]})
            fake_ok = subprocess.CompletedProcess(args=["ffprobe"], returncode=0, stdout=good_out, stderr="")
            with mock.patch("shutil.which", return_value="/usr/bin/ffprobe"), mock.patch(
                "subprocess.run", return_value=fake_ok
            ):
                rep_ok = ap.audit_package(pkg)
            self.assertTrue(rep_ok["ok"], rep_ok["findings"])

            # 3. Too short (< 60s) -> video_spec_violation
            short_out = json.dumps({"format": {"duration": "45.0"}, "streams": [{"width": 1200, "height": 675}]})
            fake_short = subprocess.CompletedProcess(args=["ffprobe"], returncode=0, stdout=short_out, stderr="")
            with mock.patch("shutil.which", return_value="/usr/bin/ffprobe"), mock.patch(
                "subprocess.run", return_value=fake_short
            ):
                rep_short = ap.audit_package(pkg)
            self.assertFalse(rep_short["ok"])
            self.assertIn("video_spec_violation", _codes(rep_short))

            # 4. Resolution too large (> 1200x675) -> video_spec_violation
            hd_out = json.dumps({"format": {"duration": "90.0"}, "streams": [{"width": 1920, "height": 1080}]})
            fake_hd = subprocess.CompletedProcess(args=["ffprobe"], returncode=0, stdout=hd_out, stderr="")
            with mock.patch("shutil.which", return_value="/usr/bin/ffprobe"), mock.patch(
                "subprocess.run", return_value=fake_hd
            ):
                rep_hd = ap.audit_package(pkg)
            self.assertFalse(rep_hd["ok"])
            self.assertIn("video_spec_violation", _codes(rep_hd))


if __name__ == "__main__":
    unittest.main()
