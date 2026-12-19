"""Unit tests for T3 protected-file digest helpers (integrity.py)."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

GRADER_DIR = Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"
sys.path.insert(0, str(GRADER_DIR))

import integrity


class TestIntegrityHelpers(unittest.TestCase):
    def test_crlf_vs_lf_normalization_and_binary_exact_hashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            txt_lf = root / "Source/main.cpp"
            txt_crlf = root / "Source/main_crlf.cpp"
            bin_a = root / "Content/map.uasset"
            bin_b = root / "Content/map_crlf.uasset"
            txt_lf.parent.mkdir(parents=True)
            bin_a.parent.mkdir(parents=True)

            txt_lf.write_bytes(b"int main() {\n    return 0;\n}\n")
            txt_crlf.write_bytes(b"int main() {\r\n    return 0;\r\n}\r\n")
            bin_a.write_bytes(b"\x00\x01\n\xff\xfe")
            bin_b.write_bytes(b"\x00\x01\r\n\xff\xfe")

            # Text files match when normalize_text=True, differ when False
            self.assertEqual(
                integrity.sha256_file(txt_lf, normalize_text=True),
                integrity.sha256_file(txt_crlf, normalize_text=True),
            )
            self.assertNotEqual(
                integrity.sha256_file(txt_lf, normalize_text=False),
                integrity.sha256_file(txt_crlf, normalize_text=False),
            )

            # Binary files (.uasset) are NEVER CRLF-normalized even with normalize_text=True
            self.assertNotEqual(
                integrity.sha256_file(bin_a, normalize_text=True),
                integrity.sha256_file(bin_b, normalize_text=True),
            )

    def test_start_digest_verification_and_tamper_missing_extra_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Source").mkdir(parents=True)
            (root / "Config").mkdir(parents=True)
            (root / "Content/Data").mkdir(parents=True)

            src_file = root / "Source/Game.cpp"
            cfg_file = root / "Config/DefaultEngine.ini"
            src_file.write_bytes(b"// starter\nvoid Tick() {}\n")
            cfg_file.write_bytes(b"[Core]\nFixedRate=60\n")

            digest = integrity.build_start_digest(root, normalize_text=True)
            self.assertTrue(integrity.verify_digests(root, digest)["ok"])

            # Converting LF -> CRLF on Windows checkout still passes start_digest
            src_file.write_bytes(b"// starter\r\nvoid Tick() {}\r\n")
            self.assertTrue(integrity.verify_digests(root, digest)["ok"])

            # Modifying content is caught
            src_file.write_bytes(b"// modified\r\nvoid Tick() { return; }\r\n")
            res_mod = integrity.verify_digests(root, digest)
            self.assertFalse(res_mod["ok"])
            self.assertEqual(res_mod["modified"], ["Source/Game.cpp"])
            self.assertEqual(res_mod["missing"], [])
            self.assertEqual(res_mod["extra"], [])

            # Restoring src, deleting cfg, and adding an extra file under Source/
            src_file.write_bytes(b"// starter\nvoid Tick() {}\n")
            cfg_file.unlink()
            extra_file = root / "Source/Injected.cpp"
            extra_file.write_bytes(b"int cheat = 1;\n")
            res_me = integrity.verify_digests(root, digest)
            self.assertFalse(res_me["ok"])
            self.assertEqual(res_me["missing"], ["Config/DefaultEngine.ini"])
            self.assertEqual(res_me["extra"], ["Source/Injected.cpp"])
            self.assertEqual(res_me["changed"], ["Config/DefaultEngine.ini", "Source/Injected.cpp"])

    def test_measuring_digest_binary_and_locked_csv_columns_and_kv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Content/Maps").mkdir(parents=True)
            (root / "Content/Data").mkdir(parents=True)

            harness_map = root / "Content/Maps/TestArena.umap"
            harness_map.write_bytes(b"\x89UMAP\x00\x01\r\n\x02\x03")

            entities_csv = root / "Content/Data/entities.csv"
            entities_csv.write_text(
                "# Entity table\n"
                "id,speed,hp,notes\n"
                "scout,12.0,50,fast unit\n"
                "heavy,5.5,200,armored unit\n",
                encoding="utf-8",
            )
            rules_csv = root / "Content/Data/rules.csv"
            rules_csv.write_text(
                "tick_rate,60\n"
                "gravity,980\n"
                "debug_hud,0\n",
                encoding="utf-8",
            )

            measuring = integrity.build_measuring_digest(
                root,
                files=["Content/Maps/TestArena.umap"],
                normalize_text=False,
                locked_tables={
                    "Content/Data/entities.csv": {
                        "columns": ["id", "speed", "hp"],
                        "unique_key_column": "id",
                    }
                },
                locked_kv={"Content/Data/rules.csv": ["tick_rate", "gravity"]},
            )
            self.assertTrue(integrity.verify_digests(root, measuring)["ok"])

            # Editing unlocked column ("notes") and unlocked key ("debug_hud") is allowed
            entities_csv.write_text(
                "id,speed,hp,notes\n"
                "heavy,5.5,200,updated note\n"
                "scout,12.0,50,another note\n",
                encoding="utf-8",
            )
            rules_csv.write_text("tick_rate,60\ngravity,980\ndebug_hud,1\n", encoding="utf-8")
            self.assertTrue(integrity.verify_digests(root, measuring)["ok"])

            # Tampering a locked column and a locked rule key and binary map is caught
            entities_csv.write_text(
                "id,speed,hp,notes\n"
                "scout,99.0,50,fast unit\n"
                "heavy,5.5,200,armored unit\n",
                encoding="utf-8",
            )
            rules_csv.write_text("tick_rate,120\ngravity,980\n", encoding="utf-8")
            harness_map.write_bytes(b"\x89UMAP\x00\x01\n\x02\x03")  # single byte changed

            res = integrity.verify_digests(root, measuring)
            self.assertFalse(res["ok"])
            self.assertEqual(res["modified"], ["Content/Maps/TestArena.umap"])
            self.assertEqual(res["table_changes"], ["Content/Data/entities.csv", "Content/Data/rules.csv"])

    def test_flat_digest_mapping_missing_file_error_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "data.bin"
            sample.write_bytes(b"binary-bytes")
            flat = {"data.bin": integrity.sha256_bytes(b"binary-bytes")}
            self.assertTrue(integrity.verify_digests(root, flat)["ok"])

            with self.assertRaises(FileNotFoundError):
                integrity.build_measuring_digest(root, files=["missing.bin"])
            with self.assertRaises(ValueError):
                integrity.file_digests(root, files=["../escape.txt"])

    def test_cli_generate_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            (root / "Source").mkdir(parents=True)
            (root / "Source/A.h").write_bytes(b"#pragma once\n")
            digest_file = Path(tmp) / "measuring_digest.json"

            rc_gen = integrity.main(
                ["generate", "--project", str(root), "--out", str(digest_file), "--dirs", "Source", "--normalize-text"]
            )
            self.assertEqual(rc_gen, 0)
            self.assertTrue(digest_file.is_file())

            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out):
                rc_ok = integrity.main(["verify", "--project", str(root), "--digest", str(digest_file), "--json"])
            self.assertEqual(rc_ok, 0)
            self.assertTrue(json.loads(out.getvalue())["ok"])

            # Tamper file -> CLI returns 1
            (root / "Source/A.h").write_bytes(b"#pragma once\nint x;\n")
            out2 = io.StringIO()
            with mock.patch.object(sys, "stdout", out2):
                rc_fail = integrity.main(["verify", "--project", str(root), "--digest", str(digest_file)])
            self.assertEqual(rc_fail, 1)
            self.assertIn("Source/A.h", out2.getvalue())


if __name__ == "__main__":
    unittest.main()
