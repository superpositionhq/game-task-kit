"""Check the reusable replay example as a standalone developer would."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FORMAT = Path(__file__).resolve().parents[1] / "task-from-game/author/PoseTrace"


class PoseTraceTest(unittest.TestCase):
    def test_example_and_handoff(self):
        compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
        if not compiler:
            self.skipTest("requires a C++17 compiler")
        example = (FORMAT / "PoseTrace.md").read_text(encoding="utf-8").split("```cpp\n")[1].split("```")[0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            shutil.copyfile(FORMAT / "PoseTrace.h", path / "PoseTrace.h")
            def run(name, code):
                source = path / (name + ".cpp")
                exe = path / (name + ".exe")
                flags = (["/nologo", "/std:c++17", "/EHsc", "/Fe:" + str(exe)]
                         if Path(compiler).stem.lower() == "cl" else ["-std=c++17", "-o", str(exe)])
                source.write_text(code, encoding="utf-8")
                subprocess.run([compiler, *flags, str(source)], cwd=path, check=True)
                return [json.loads(line) for line in subprocess.check_output([str(exe)], cwd=path).splitlines()]

            row, = run("demo", example)
            self.assertEqual((row["v"], row["actor"], row["tick"], row["size"]), (1, "dial", 0, [800, 450]))
            self.assertEqual([j[:2] for j in row["joints"]], [["pivot", ""], ["tip", "pivot"]])
            self.assertEqual(row["weapon"], ["", ""])
            self.assertEqual(row["action"], ["turn", 1, 0, "active", False])
            position = row["joints"][1][4:7] + [1]
            matrix = row["projection"]
            u, v, w = [sum(a * b for a, b in zip(position, matrix[i:i+4])) for i in (0, 4, 8)]
            self.assertEqual((u / w, v / w), (410, 225))

            rows = run("handoff", r'''
#include "PoseTrace.h"
#include <iostream>
#include <limits>
int main() {
    const double camera[12] = {0,1,0,400, 0,0,-1,225, 0,0,0,1};
    for (int t = 0; t < 2; ++t) {
        PoseTrace::Frame f("run", t, "unit", 7, 800, 450, camera);
        f.Joint("base", "", "mesh", "root", 0, 0, 0);
        f.Joint("arm", "base", "draw", "part", 0, t, 0);
        f.Weapon("tool", t ? "arm" : "base");
        std::cout << f.Line();
        f.Joint("bad", "base", "point", "bad", 0, 0, std::numeric_limits<double>::infinity());
        if (f.Good() || !f.Line().empty()) return 1;
    }
}
''')
            self.assertEqual([(r["tick"], r["spawn"], r["weapon"]) for r in rows],
                             [(0, 7, ["tool", "base"]), (1, 7, ["tool", "arm"])])
