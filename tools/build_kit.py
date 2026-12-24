#!/usr/bin/env python3
"""Build the starter folder that game makers download: the skill with the shared grader pieces in it.

    python tools/build_kit.py <folder of shared pieces> <out.zip>
    python tools/build_kit.py --check-hygiene

The shared pieces and the programs they carry (Python, FFmpeg, Tesseract) are too big for this repository, so they are
only in the zip on the releases page. Standard library only.
"""
import re
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "task-from-game"
GRADER = "template/tests/grader/shared/"
PIECES = {"win_engine": GRADER, "win_game_exit": GRADER, "win_package": GRADER, "win_real_input": GRADER,
          "win_tesseract": GRADER, "win_python": "template/tests/"}
LEAVE_OUT = {"proof", "vm", "__pycache__", "README.md", ".DS_Store", ".gitignore"}
POINTER = b"version https://git-lfs.github.com/spec/"
TEXT_SUFFIXES = {".py", ".md", ".json", ".toml", ".bat", ".ps1", ".txt", ".cs", ".cpp", ".h", ".yml", ".yaml"}
MOJIBAKE = ("\u00e2\u20ac\u201d", "\u00e2\u20ac\u201c", "\u00e2\u20ac\u2122")
OURS = re.compile(
    r"\bGA-?\d{3}\b|\bUE5-\d+\b|\b150-game\b|\bruns\.py\b|\burn:sf-[a-z0-9:-]+"
    r"|\bgs://|[A-Za-z]:\\Users\\|/Users/|/home/[A-Za-z0-9._-]+/"
    r"|superpositionhq(?!/game-task-kit)",
    re.I,
)


def check_hygiene(repo=REPO):
    tracked = subprocess.check_output(["git", "ls-files"], cwd=repo, text=True).splitlines()
    findings = []
    for rel in tracked:
        if rel == "tools/build_kit.py":
            continue
        path = repo / rel
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            findings.append(f"{rel}: invalid UTF-8 ({exc})")
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(token in line for token in MOJIBAKE):
                findings.append(f"{rel}:{lineno}: UTF-8 mojibake sequence")
            if found := OURS.search(line):
                findings.append(f"{rel}:{lineno}: {found[0]}")
    if findings:
        sys.exit("public hygiene check failed:\n  " + "\n  ".join(findings))
    print(f"public hygiene check passed ({len(tracked)} tracked files)")


def package_source(path):
    """Drop the legacy parent PID dependency. The helper already owns cleanup in finally."""
    source = path.read_text(encoding="utf-8")
    legacy = ',\n            "--owner-pid", str(os.getpid())]'
    if legacy in source and "child.terminate()" in source and "child.wait()" in source:
        source = source.replace(legacy, "]")
    if "--owner-pid" in source:
        sys.exit(f"Review changed Zen ownership in {path} before release")
    compile(source, str(path), "exec")
    return source


def main():
    if sys.argv[1:] == ["--check-hygiene"]:
        check_hygiene()
        return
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
    private = [f"{p}: {found[0]}" for p, rel in entries if "tests/python/" not in rel and p.suffix.lower() in TEXT_SUFFIXES
               and (found := OURS.search(p.read_text(encoding="utf-8", errors="replace")))]
    if private:
        sys.exit("these name our own tasks or machines:\n  " + "\n  ".join(private))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in entries:
            if rel == GRADER + "win_package/package.py":
                z.writestr("task-from-game/" + rel, package_source(path))
            else:
                z.write(path, "task-from-game/" + rel)
    print(f"{out}: {len(entries)} files, {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
