"""No real focus changes, inputs or visible windows."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock, patch, call
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"))
import focus_probe as fp


class Focus(unittest.TestCase):
    def setUp(self):
        self.d = Mock(hwnd=51, pid=30, recording=True)
        self.d.xdo.pid_of.return_value = os.getpid()
        self.u = self.d.user
        self.u.GetSystemMetrics.return_value = 0
        self.u.CreateWindowExW.return_value = 77
        self.u.PeekMessageW.return_value = False
        self.u.GetForegroundWindow.return_value = 51

        def switch(hwnd):
            self.u.GetForegroundWindow.return_value = hwnd
            return True
        self.u.SetForegroundWindow.side_effect = switch

    def run_probe(self):
        with patch.object(fp, "time") as t:
            t.monotonic.side_effect = [10, 10, 10.25, 10.25, 10.26]
            return fp.transfer(self.d, .25)

    def test_success_and_video_evidence(self):
        data = self.run_probe()
        self.assertTrue(self.u.CreateWindowExW.call_args.args[3] & 0x100)
        self.assertEqual(self.u.SetForegroundWindow.call_args_list, [call(77), call(51)])
        self.u.DestroyWindow.assert_called_once_with(77)
        self.d.xdo.send.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            w = folder / "window"
            w.mkdir()
            (w / "focus-loss.json").write_text(json.dumps(data))
            (w / "input.jsonl").write_text('{"event":"start","window":"51","monotonic_s":9}\n'
                                           '{"event":"focus_loss","args":[0.25]}\n')
            self.assertEqual(fp.interval(folder, .25), (1, 1.25))
            with self.assertRaises(ValueError):
                fp.interval(folder, 1)
            (w / "input.jsonl").write_text('{"event":"start","window":"52","monotonic_s":9}\n')
            with self.assertRaises(ValueError):
                fp.interval(folder, .25)

    def test_foreign_window_never_reclaimed(self):
        self.u.GetForegroundWindow.side_effect = [51, 77, 99]
        with self.assertRaisesRegex(fp.Interrupted, "unexpected"):
            self.run_probe()
        self.u.SetForegroundWindow.assert_called_once_with(77)
        self.u.DestroyWindow.assert_called_once_with(77)

    def test_blocked_or_wrong_helper(self):
        self.d.xdo.pid_of.return_value = -1
        with self.assertRaisesRegex(fp.Interrupted, "changed"):
            self.run_probe()
        self.u.SetForegroundWindow.assert_not_called()
        self.d.xdo.pid_of.return_value = os.getpid()
        self.u.SetForegroundWindow.side_effect = [False]
        with self.assertRaisesRegex(fp.Interrupted, "refused"):
            self.run_probe()

    def test_popup_during_transfer(self):
        self.d._surface.side_effect = [None, None, fp.Interrupted("covered")]
        with self.assertRaisesRegex(fp.Interrupted, "covered"):
            self.run_probe()
        self.u.SetForegroundWindow.assert_called_once_with(77)

    def test_validation(self):
        row = [1, "focus_loss", 1.5]
        for rows in [[row, row], [[0, "keydown", "w"], row], [[0, "mousedown", 1], row],
                     [[0, "focus_loss", 4]], [[0, "focus_loss", True]], [row+[77]]]:
            with self.assertRaises(ValueError):
                list(fp.validate(rows))
        self.assertEqual(list(fp.validate([[0, "keydown", "w"], [1, "keyup", "w"], row])), [1.5])
