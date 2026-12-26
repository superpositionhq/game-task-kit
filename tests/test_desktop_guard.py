"""Exercise interruption and recovery without sending any real desktop input."""
import ctypes
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

GRADER = Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"
sys.path.insert(0, str(GRADER))
import desktop_guard as dg
import grade


class Guard(unittest.TestCase):
    def setUp(self):
        d = self.d = dg.Desktop.__new__(dg.Desktop)
        d.unlocked = Mock(return_value=True)
        d.hwnd, d.pid, d.recording = 51, 31, True
        d.xdo, d.user = Mock(), Mock()
        d.xdo.geometry.return_value = (0, 0, 1200, 675)
        d.xdo.pid_of.return_value = d.pid
        d.xdo.windows.return_value = [51, 52]
        d.user.IsIconic.return_value = False
        d.user.GetForegroundWindow.return_value = d.hwnd
        d.user.GetAncestor.return_value = 51
        d.user.GetWindowRect.side_effect = self.rect
        d.dwm = Mock(return_value=0)
        d.xdo.INPUT_MOUSE = 0
        self.sender = d.xdo.send
        self.tool = Mock()
        d.install(self.tool)

    @staticmethod
    def rect(hwnd, ref):
        box = ctypes.cast(ref, ctypes.POINTER(dg.w.RECT)).contents
        box.left, box.top, box.right, box.bottom = (1198, 660, 1300, 680)
        return True

    def key(self):
        self.d.xdo.send(SimpleNamespace(type=1))

    def test_each_play_may_take_the_focus_after_the_one_before(self):
        user, dwm = Mock(), Mock()
        with patch.object(dg.ctypes, "WinDLL", side_effect=lambda name, **_: user if name == "user32" else dwm,
                          create=True):
            dg.Desktop(Mock())
        user.SystemParametersInfoW.assert_called_once_with(0x2001, 0, None, 0)

    def test_focus_loss_is_not_reclaimed_with_input(self):
        self.key()
        self.d.user.GetForegroundWindow.return_value = 999
        with self.assertRaises(dg.Interrupted):
            self.key()
        with self.assertRaises(dg.Interrupted):
            self.d.xdo.focus(51)
        self.d.user.SetForegroundWindow.assert_not_called()
        self.sender.assert_called_once()

    def test_popup_without_focus_and_partial_overlap(self):
        self.d.xdo.windows.return_value = [52, 51]
        with self.assertRaisesRegex(dg.Interrupted, "covered"):
            self.key()
        self.sender.assert_not_called()

    def test_last_instant_change(self):
        self.d.user.GetForegroundWindow.side_effect = [51, 999]
        with self.assertRaisesRegex(dg.Interrupted, "before input"):
            self.key()
        self.sender.assert_not_called()

    def test_refused_input_is_an_interruption(self):
        self.sender.side_effect = OSError("blocked")
        with self.assertRaisesRegex(dg.Interrupted, "refused"):
            self.key()

    def test_mouse_never_clicks_foreign_window(self):
        self.d.user.GetAncestor.return_value = 52
        with self.assertRaisesRegex(dg.Interrupted, "pointer"):
            self.d.xdo.send(SimpleNamespace(type=0, mi=SimpleNamespace(dwFlags=2)))
        self.sender.assert_not_called()

    def test_lock_and_reused_handle(self):
        self.d.unlocked.return_value = False
        with self.assertRaisesRegex(dg.Interrupted, "locked"):
            self.key()
        self.d.unlocked.return_value = True
        self.d.xdo.pid_of.return_value = 999
        with self.assertRaisesRegex(dg.Interrupted, "changed"):
            self.key()
        self.sender.assert_not_called()

    def test_preflight_requires_five_clear_samples(self):
        self.d.xdo.windows.side_effect = [[51], [52, 51]] + [[51]] * 5
        with patch.object(dg.time, "sleep"):
            self.tool.fit_window(51, None)
        self.assertEqual(self.d.xdo.windows.call_count, 7)
        self.sender.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Win32 desktop")
    def test_windows_api_readonly(self):
        d = dg.Desktop(None)
        self.assertIsInstance(d.unlocked(), bool)


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "plays"
        self.calls = []

    def run_queue(self, run, names):
        with patch.object(grade, "window", run), patch.object(grade.time, "sleep"), patch.object(grade, "say"):
            grade.window_queue(None, "Game", [{"name": n} for n in names], self.root)

    def interrupt(self, exe, play, folder, title):
        self.calls.append(play["name"])
        folder.mkdir(parents=True)
        (folder / "window.webm").write_bytes(b"private")
        raise dg.Interrupted("covered")

    def test_retry_only_failed_trial_after_other_work(self):
        def run(exe, play, folder, title):
            if not self.calls:
                self.interrupt(exe, play, folder, title)
            self.assertFalse(folder.exists())
            folder.mkdir()
            self.calls.append(play["name"])
            (folder / "play.json").write_text("{}")
        self.run_queue(run, ["a", "b"])
        self.assertEqual(self.calls, ["a", "b", "a"])
        self.assertFalse(list(self.root.rglob("*.webm")))
        self.assertEqual(len(list(self.root.rglob("play.json"))), 2)

    def test_persistent_interruptions_stop_without_score(self):
        (self.root / "completed").mkdir(parents=True)
        saved = self.root / "completed/play.json"
        saved.write_text("{}")
        with self.assertRaisesRegex(grade.CheckerError, "Pending: a"):
            self.run_queue(self.interrupt, ["a"])
        self.assertEqual(self.calls, ["a"] * 3)
        self.assertEqual(list(self.root.rglob("play.json")), [saved])
        self.assertFalse(list(self.root.rglob("*.webm")))
        log = (self.root.parent / "desktop-events.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(log[-1])["pending"], ["a"])

    def test_no_retry_for_unrelated_errors(self):
        run = Mock(side_effect=grade.CheckerError("broken recorder"))
        with self.assertRaisesRegex(grade.CheckerError, "broken recorder"):
            self.run_queue(run, ["a"])
        run.assert_called_once()

    def test_never_remove_existing_evidence(self):
        (self.root / "a").mkdir(parents=True)
        with self.assertRaises(grade.CheckerError):
            self.run_queue(self.interrupt, ["a"])
        self.assertTrue((self.root / "a").is_dir())

    def test_stable_per_executable_and_no_stale_reuse(self):
        def stage(root, data):
            exe = root / "run-001/archive/Windows/Game.exe"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(data)
            (root / "result.json").write_text(json.dumps({"exe": str(exe)}))
            dest = grade.stable_archive(exe, root)
            self.assertEqual(dest.read_bytes(), data)
            self.assertEqual(json.loads((root / "result.json").read_text())["exe"], str(dest))
            return dest.relative_to(root)
        first = stage(self.root, b"a")
        self.assertEqual(first, stage(self.root.parent / "other", b"a"))
        self.assertNotEqual(first, stage(self.root, b"b"))
        self.assertNotEqual(first, stage(self.root, b"a"))


class DesktopCapturePreflight(unittest.TestCase):
    def test_solid_black_and_near_black_frames_fail(self):
        # All-zero BGRA frame.
        black = bytes(32 * 32 * 4)
        res = dg.check_desktop_frame_non_black(black, 32, 32)
        self.assertFalse(res["ok"])
        self.assertEqual(res["max_channel"], 0)
        self.assertEqual(res["non_black_pixels"], 0)
        self.assertEqual(res["non_black_ratio"], 0.0)
        self.assertEqual(res["mean_luma"], 0.0)
        self.assertEqual(res["luma_variance"], 0.0)

        # Opaque solid-black frame (alpha=255 must not fool the RGB check).
        opaque_black = bytes([0, 0, 0, 255]) * (32 * 32)
        res_opaque = dg.check_desktop_frame_non_black(opaque_black, 32, 32)
        self.assertFalse(res_opaque["ok"])
        self.assertEqual(res_opaque["max_channel"], 0)

        # Near-black noise (all RGB channels <= threshold=8).
        near_black = bytes([(i % 7, (i * 3) % 8, (i * 5) % 9, 255)[j] for i in range(64 * 64) for j in range(4)])
        res_noise = dg.check_desktop_frame_non_black(near_black, 64, 64)
        self.assertFalse(res_noise["ok"])
        self.assertLessEqual(res_noise["max_channel"], dg.DEFAULT_BLACK_CHANNEL_THRESHOLD)
        self.assertEqual(res_noise["non_black_ratio"], 0.0)

        # Single stray bright pixel in a 100x100 black frame (ratio 0.0001 < 0.001).
        stray = bytearray(100 * 100 * 4)
        stray[0:4] = bytes([255, 255, 255, 255])
        res_stray = dg.check_desktop_frame_non_black(stray, 100, 100)
        self.assertFalse(res_stray["ok"])
        self.assertEqual(res_stray["max_channel"], 255)
        self.assertLess(res_stray["non_black_ratio"], dg.DEFAULT_MIN_NON_BLACK_RATIO)

    def test_normal_desktop_frames_pass(self):
        # Typical desktop frame with varying brightness/variance.
        w, h = 64, 64
        buf = bytearray(w * h * 4)
        for idx in range(w * h):
            buf[idx * 4:idx * 4 + 4] = bytes([(idx * 3) % 200 + 20, (idx * 5) % 180 + 30, 90, 255])
        res = dg.check_desktop_frame_non_black(buf, w, h)
        self.assertTrue(res["ok"])
        self.assertGreater(res["max_channel"], dg.DEFAULT_BLACK_CHANNEL_THRESHOLD)
        self.assertEqual(res["non_black_ratio"], 1.0)
        self.assertGreater(res["mean_luma"], 20.0)
        self.assertGreater(res["luma_variance"], 0.0)

        # Solid non-black desktop wallpaper (uniform color, zero variance -> still valid).
        solid_blue = bytes([215, 120, 0, 255]) * (32 * 32)
        res_solid = dg.check_desktop_frame_non_black(solid_blue, 32, 32)
        self.assertTrue(res_solid["ok"])
        self.assertEqual(res_solid["luma_variance"], 0.0)

        # Black wallpaper with a 4-row taskbar at the bottom (4/64 = 6.25% non-black).
        taskbar = bytearray(64 * 64 * 4)
        row_bytes = 64 * 4
        taskbar[60 * row_bytes:] = bytes([60, 60, 60, 255]) * (4 * 64)
        res_bar = dg.check_desktop_frame_non_black(taskbar, 64, 64)
        self.assertTrue(res_bar["ok"])
        self.assertAlmostEqual(res_bar["non_black_ratio"], 4 / 64, places=4)

        # Large frame (> 65536 pixels) exercises stride sampling for both black and non-black.
        big_w, big_h = 400, 200
        self.assertFalse(dg.check_desktop_frame_non_black(bytes(big_w * big_h * 4), big_w, big_h)["ok"])
        self.assertTrue(dg.check_desktop_frame_non_black(bytes([40, 80, 120, 255]) * (big_w * big_h), big_w, big_h)["ok"])

    def test_invalid_frame_inputs_raise_value_error(self):
        with self.assertRaises(ValueError):
            dg.check_desktop_frame_non_black(b"", 0, 10)
        with self.assertRaises(ValueError):
            dg.check_desktop_frame_non_black(b"\x00" * 16, 2, -2)
        with self.assertRaises(ValueError):
            dg.check_desktop_frame_non_black(b"\x00" * 16, True, 4)
        with self.assertRaises(ValueError):
            dg.check_desktop_frame_non_black(b"\x00" * 10, 2, 2)

    def test_preflight_desktop_capture_pass_fail_and_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            artifacts = Path(tmp)

            # Solid-black injected frame fails fast and writes diagnostic JSON.
            black = bytes(16 * 16 * 4)
            with self.assertRaisesRegex(RuntimeError, r"Desktop capture preflight failed.*solid black.*aborting before build/play"):
                dg.preflight_desktop_capture(capture_fn=lambda: (black, 16, 16), artifacts_dir=artifacts)
            diag = json.loads((artifacts / "desktop-preflight.json").read_text(encoding="utf-8"))
            self.assertFalse(diag["ok"])
            self.assertEqual(diag["mode"], "injected")
            self.assertEqual(diag["max_channel"], 0)

            # Capture backend error fails fast and writes error diagnostic.
            def broken_capture():
                raise RuntimeError("GetDC(None) failed")

            with self.assertRaisesRegex(RuntimeError, r"Desktop capture preflight failed.*GetDC\(None\) failed"):
                dg.preflight_desktop_capture(capture_fn=broken_capture, artifacts_dir=artifacts)
            diag_err = json.loads((artifacts / "desktop-preflight.json").read_text(encoding="utf-8"))
            self.assertFalse(diag_err["ok"])
            self.assertIn("GetDC(None) failed", diag_err["error"])

            # Non-black frame passes and writes ok diagnostic JSON.
            good = bytes([50, 100, 150, 255]) * (16 * 16)
            res = dg.preflight_desktop_capture(capture_fn=lambda: (good, 16, 16), artifacts_dir=artifacts)
            self.assertTrue(res["ok"])
            self.assertEqual(res["max_channel"], 150)
            diag_ok = json.loads((artifacts / "desktop-preflight.json").read_text(encoding="utf-8"))
            self.assertTrue(diag_ok["ok"])
            self.assertEqual(diag_ok["width"], 16)

    def test_preflight_non_windows_and_skipped_paths(self):
        called = []

        def should_not_run():
            called.append(True)
            return bytes(16), 2, 2

        # Disabled via enabled=False.
        self.assertEqual(
            dg.preflight_desktop_capture(enabled=False, capture_fn=should_not_run),
            {"ok": True, "mode": "skipped"},
        )
        # Disabled via env opt-out.
        self.assertEqual(
            dg.preflight_desktop_capture(capture_fn=should_not_run, env={dg.SKIP_PREFLIGHT_ENV: "1"}),
            {"ok": True, "mode": "skipped"},
        )
        self.assertEqual(called, [])

        # Non-Windows skips live GDI capture cleanly.
        with patch.object(dg, "_is_windows", return_value=False):
            self.assertEqual(dg.preflight_desktop_capture(env={}), {"ok": True, "mode": "non-windows"})
            with self.assertRaisesRegex(RuntimeError, "only available on Windows"):
                dg.capture_desktop_frame_gdi()

    def test_capture_desktop_frame_gdi_mocked_win32(self):
        w, h = 8, 4
        order = []
        pixel_fill = [bytes([20, 40, 80, 255]) * (w * h)]

        user = Mock()
        user.GetSystemMetrics.side_effect = lambda idx: w if idx == 0 else h
        user.GetDC.return_value = 101
        user.ReleaseDC.side_effect = lambda hwnd, dc: (order.append(("ReleaseDC", hwnd, dc)), 1)[1]

        gdi = Mock()
        gdi.CreateCompatibleDC.return_value = 202
        gdi.CreateCompatibleBitmap.return_value = 303
        gdi.SelectObject.side_effect = lambda dc, obj: (order.append(("SelectObject", obj)), 404 if obj == 303 else 303)[1]
        gdi.BitBlt.side_effect = lambda *a: (order.append(("BitBlt", a[-1])), 1)[1]
        gdi.DeleteObject.side_effect = lambda obj: (order.append(("DeleteObject", obj)), 1)[1]
        gdi.DeleteDC.side_effect = lambda dc: (order.append(("DeleteDC", dc)), 1)[1]

        def fake_get_dibits(dc, bmp, start, lines, buf, bmi_ref, usage):
            order.append(("GetDIBits", bmp, lines))
            bmi = ctypes.cast(bmi_ref, ctypes.POINTER(dg._BITMAPINFO)).contents
            self.assertEqual(bmi.bmiHeader.biSize, 40)
            self.assertEqual(bmi.bmiHeader.biWidth, w)
            self.assertEqual(bmi.bmiHeader.biHeight, -h)
            self.assertEqual(bmi.bmiHeader.biBitCount, 32)
            ctypes.memmove(buf, pixel_fill[0], len(pixel_fill[0]))
            return h

        gdi.GetDIBits.side_effect = fake_get_dibits

        def fake_windll(name, **kwargs):
            return user if name == "user32" else gdi

        with patch.object(dg, "_is_windows", return_value=True), \
             patch.object(dg.ctypes, "WinDLL", side_effect=fake_windll, create=True):
            res = dg.preflight_desktop_capture(env={})
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "gdi")
            self.assertEqual((res["width"], res["height"]), (w, h))

            # Verify GDI resource lifecycle: SelectObject restores old bitmap BEFORE GetDIBits,
            # followed by DeleteObject, DeleteDC, ReleaseDC.
            user.GetDC.assert_called_with(None)
            self.assertEqual(
                [step[0] for step in order],
                ["SelectObject", "BitBlt", "SelectObject", "GetDIBits", "DeleteObject", "DeleteDC", "ReleaseDC"],
            )
            self.assertEqual(order[2], ("SelectObject", 404))

            # Same mocked GDI returning all-zero black frame fails fast.
            pixel_fill[0] = bytes(w * h * 4)
            with self.assertRaisesRegex(RuntimeError, "solid black"):
                dg.preflight_desktop_capture(env={})


if __name__ == "__main__":
    unittest.main()
