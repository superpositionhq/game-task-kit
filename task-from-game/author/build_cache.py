"""Development builds only. Never read from this cache in a formal grade."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from job_slots import slot

HERE = Path(__file__).resolve().parent
GRADER = HERE.parent / "template/tests/grader"
PACKAGER = GRADER / "shared/win_package/package.py"
PLUGIN = HERE / "KitFrames"
GENERATED = {"Binaries", "Saved", "Intermediate", "DerivedDataCache", ".vs", ".git", "__pycache__"}


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def signature(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def raise_io(error):
    raise error


def files(root, project=False):
    if not root.is_dir():
        raise ValueError(f"Missing folder {root}")
    for base, dirs, names in os.walk(root, onerror=raise_io):
        base = Path(base)
        if project and base == root:
            dirs[:] = [d for d in dirs if d not in GENERATED]
        for name in dirs + names:
            p = base / name
            if p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Linked input is not safe to cache: {p}")
        for name in names:
            yield base / name


def tree(root, project=False):
    return {p.relative_to(root).as_posix(): sha(p) for p in files(root, project)}


def copy_verified(source, dest, expected):
    dest.mkdir(parents=True, exist_ok=False)
    for rel, digest in expected.items():
        item = dest / rel
        item.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, item)
        if sha(item) != digest:
            raise RuntimeError(f"Changed during copy: {rel}")


def engine_key(engine):
    folder = engine / "Engine"
    return {rel: sha(folder/rel) for rel in (
        "Build/Build.version", "Build/BatchFiles/Build.bat", "Build/BatchFiles/RunUAT.bat",
        "Binaries/Win64/UnrealEditor-Cmd.exe", "Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.dll")}


def recipe(project, engine, instrument, toolchain):
    if not toolchain.strip():
        raise ValueError("Name the local SDK, compiler and external plugin revision")
    return dict(source=tree(project, project=True), engine=engine_key(engine), root=str(engine.resolve()),
                compiler=toolchain, packaging=sha(PACKAGER), layout=sha(Path(__file__)),
                plugin=tree(PLUGIN) if instrument else None)


def enable_capture(project):
    dest = project / "Plugins/KitFrames"
    copy_verified(PLUGIN, dest, tree(PLUGIN))
    path = project / "UEGame.uproject"
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    plugins = data.setdefault("Plugins", [])
    if any(p["Name"].lower() == "kitframes" for p in plugins):
        raise ValueError("Conflicting private capture plugin")
    plugins.append(dict(Name="KitFrames", Enabled=True))
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def build(project, engine, work):
    # All editor, cook, cache and staging writes belong to the disposable copy.
    output = work / "packaged"
    result = subprocess.run([sys.executable, "-X", "utf8", str(PACKAGER), "--project",
                             str(project / "UEGame.uproject"), "--out", str(output), "--engine-root", str(engine),
                             "--timeout", "3600"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("Packaging failed: " + result.stderr[-1600:])
    archive = Path(json.loads((output / "result.json").read_text(encoding="utf-8"))["run_dir"]) / "archive"
    if not archive.resolve().is_relative_to(output.resolve()):
        raise ValueError("Unexpected archive path")
    return archive


def game_binary(archive):
    folder = archive / "Windows/UEGame/Binaries/Win64"
    choices = [folder / "UEGame.exe", folder / "UEGame-Win64-Development.exe",
               archive / "Windows/Engine/Binaries/Win64/UnrealGame.exe"]
    return next(p for p in choices if p.is_file() and p.stat().st_size)


def manifest(entry, key):
    data = json.loads((entry / "manifest.json").read_text(encoding="utf-8"))
    if data["key"] != key or data["files"] != tree(entry / "archive"):
        raise ValueError("Invalid cache manifest")
    game_binary(entry / "archive")
    return data["files"]


def prepare(project, engine, cache, dest, instrument, toolchain, report=None, builder=build):
    project, engine, cache, dest = (Path(p).resolve() for p in (project, engine, cache, dest))
    if not (project / "UEGame.uproject").is_file():
        raise ValueError("Expected a UEGame project folder")
    if any(p.is_relative_to(project) for p in (dest, cache)) or dest.is_relative_to(cache):
        raise ValueError("Keep source, job output and build cache separate")
    cache.mkdir(parents=True, exist_ok=True)
    with slot("build", timeout=7200, report=report):
        spec = recipe(project, engine, instrument, toolchain)
        key = signature(spec)
        entry = cache / key
        hit = entry.exists()
        if hit:
            try:
                listing = manifest(entry, key)
            except (ValueError, OSError, KeyError, StopIteration, TypeError):
                entry.rename(cache / ("invalid-" + uuid.uuid4().hex))
                hit = False
        if not hit:
            with tempfile.TemporaryDirectory(prefix="build-", dir=cache) as tmp:
                tmp = Path(tmp)
                scratch = tmp / "project"
                copy_verified(project, scratch, spec["source"])
                if instrument:
                    enable_capture(scratch)
                archive = builder(scratch, engine, tmp)
                game_binary(archive)
                if spec != recipe(project, engine, instrument, toolchain):
                    raise RuntimeError("Build inputs changed. Retry from a stable snapshot")
                listing = tree(archive)
                stage = tmp / "publish"
                stage.mkdir()
                archive.rename(stage / "archive")
                (stage / "manifest.json").write_text(json.dumps(dict(key=key, files=listing)), encoding="utf-8")
                stage.rename(entry)
        copy_verified(entry / "archive", dest, listing)
        return dict(key=key, hit=hit, instrument=instrument, exe=str(game_binary(dest)),
                    bytes=sum((dest / name).stat().st_size for name in listing))
