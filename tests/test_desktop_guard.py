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


if __name__ == "__main__":
    unittest.main()
