#!/usr/bin/env python3
"""Build the starter folder that game makers download: the skill with the shared grader pieces in it.

    python tools/build_kit.py <folder of shared pieces> <out.zip>

The shared pieces and the programs they carry (Python, FFmpeg, Tesseract) are too big for this repository, so they are
only in the zip on the releases page. Standard library only.
"""
import re
import sys
import zipfile
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "task-from-game"
GRADER = "template/tests/grader/shared/"
PIECES = {"win_engine": GRADER, "win_game_exit": GRADER, "win_package": GRADER, "win_real_input": GRADER,
          "win_tesseract": GRADER, "win_python": "template/tests/"}
LEAVE_OUT = {"proof", "vm", "__pycache__", "README.md", ".DS_Store", ".gitignore"}
POINTER = b"version https://git-lfs.github.com/spec/"
OURS = re.compile(r"\bGA-?\d{3}\b|\bgs://|[A-Za-z]:\\Users\\|/Users/|superpositionhq(?!/game-task-kit)", re.I)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    shared, out = Path(sys.argv[1]), Path(sys.argv[2])
    entries = [(p, p.relative_to(SKILL).as_posix()) for p in sorted(SKILL.rglob("*"))
               if p.is_file() and not {"__pycache__", ".DS_Store"} & set(p.parts)]
    for piece, where in PIECES.items():
        folder = "python" if piece == "win_python" else piece
        found = [p for p in sorted((shared / piece).rglob("*"))
                 if p.is_file() and not LEAVE_OUT & set(p.relative_to(shared / piece).parts)]
        if not found:
            sys.exit(f"{shared / piece} is missing")
        entries += [(p, f"{where}{folder}/{p.relative_to(shared / piece).as_posix()}") for p in found]
    stubs = [str(p) for p, _ in entries if p.stat().st_size < 300 and p.read_bytes().startswith(POINTER)]
    if stubs:
        sys.exit("these are Git LFS pointers, not files:\n  " + "\n  ".join(stubs))
    private = [f"{p}: {found[0]}" for p, rel in entries if "tests/python/" not in rel and p.suffix in
               {".py", ".md", ".json", ".toml", ".bat", ".ps1", ".txt", ".cs", ".cpp", ".h"}
               and (found := OURS.search(p.read_text(encoding="utf-8", errors="replace")))]
    if private:
        sys.exit("these name our own tasks or machines:\n  " + "\n  ".join(private))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in entries:
            z.write(path, "task-from-game/" + rel)
    print(f"{out}: {len(entries)} files, {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
