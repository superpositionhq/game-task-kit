"""Local-only replay checks. No Unreal installation or live desktop needed."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"))
import offscreen_probe as probe


class Offscreen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.exe = self.root / "Binaries/Win64/Game.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.inputs = self.root / "replay.txt"
        self.inputs.touch()
        self.args = (self.exe, self.root, self.inputs, 1, 10, 18)
        for index in range(10):
            (self.root / f"MovieFrame{index:05d}.png").write_bytes(
                b"\x89PNG\r\n\x1a\n" + bytes(8) + struct.pack(">II", 1200, 675))
        self.status = self.root / "status.jsonl"
        self.status.write_text("\n".join(json.dumps({"time": n}) for n in (0, 1)))

    def test_timed_replay_arguments(self):
        args = probe.command(*self.args, ["Play", "Rate=3.2"])
        for arg in ["-RenderOffscreen", "-UseFixedTimeStep", "-DumpMovie", "-FPS=10", "-Play",
                    "-Rate=3.2", "-InputFile=" + str(self.inputs), "-UserDir=" + str(self.root)]:
            self.assertIn(arg, args)
        self.assertNotIn("-nullrhi", args)

    def test_reject_overrides(self):
        for arg in ["Duration=8", "FPS=90", "Foo -fullscreen", "ExecCmds=shot", "nullrhi", "UserDir=x"]:
            with self.assertRaises(ValueError):
                probe.command(*self.args, [arg])

    def test_gaps_and_timing(self):
        self.assertEqual(len(probe.validate(self.root, 1, 10)), 10)
        with self.assertRaisesRegex(ValueError, "clock"):
            probe.validate(self.root, 1, 60)
        (self.root / "MovieFrame00004.png").unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            probe.validate(self.root, 1, 10)

    def test_dimensions_and_incomplete_play(self):
        self.status.write_text('{"time": 0}\n{"time": 0.5}')
        with self.assertRaisesRegex(ValueError, "complete replay"):
            probe.validate(self.root, 1, 10)
        (self.root / "MovieFrame00002.png").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "dimensions"):
            probe.validate(self.root, 1, 10)

    def test_never_replace_an_existing_run(self):
        with self.assertRaises(FileExistsError):
            probe.probe(*self.args, [], 5, False)


if __name__ == "__main__":
    unittest.main()
