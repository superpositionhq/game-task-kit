"""Render a short timed replay on the local GPU. No desktop capture, focus calls or live input."""
import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time

from desktop_guard import NO_UDP
from job_slots import slot

BIN = Path(__file__).resolve().parent / "shared/win_real_input/bin"
RESERVE = 1024 ** 3


def command(exe, out, inputs, duration, fps, seed, options):
    # Use the packaged game binary directly. A launcher would hide the actual game PID.
    if exe.parent.name.lower() != "win64" or exe.suffix.lower() != ".exe" or not exe.is_file():
        raise ValueError("Pass the packaged Binaries/Win64 game .exe, not the Windows launcher")
    if not inputs.is_file():
        raise ValueError("Missing timed input file")
    if not 0 < duration <= 60 or not 1 <= fps <= 120:
        raise ValueError("Use a short probe (up to 60 seconds, 1-120 simulation frames/s)")
    for key in options:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(=[-A-Za-z0-9_.]+)?", key):
            raise ValueError("Use one simple gameplay parameter per --option, without the leading dash")
        if key.split("=")[0].lower() in {"userdir", "duration", "fps", "inputfile", "statusfile", "seed",
                                        "exec", "execcmds", "nullrhi", "fullscreen", "abslog", "renderoffscreen",
                                        "kitframes", "dumpmovie", "resx", "resy", "usefixedtimestep", "windowed"}:
            raise ValueError("Reserved parameter: " + key)
    return [str(exe), "-RenderOffscreen", "-unattended", "-nosplash", "-nosound", "-notraceserver", NO_UDP,
            "-dx12", "-windowed", "-ForceRes", "-ResX=1200", "-ResY=675", "-UseFixedTimeStep", f"-FPS={fps}",
            "-DumpMovie", f"-Seed={seed}", f"-Duration={duration}", f"-InputFile={inputs}",
            f"-UserDir={out}", f"-StatusFile={out / 'status.jsonl'}", f"-abslog={out / 'game.log'}",
            *("-" + opt for opt in options)]


def render(args, out, timeout, limit):
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = ctypes.c_void_p
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    deadline = time.monotonic() + timeout
    check = 0
    with subprocess.Popen(args, cwd=Path(args[0]).parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) as game:
        try:
            while game.poll() is None:
                pid = ctypes.c_ulong()
                user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(pid))
                if pid.value == game.pid:
                    raise RuntimeError("Build took foreground. Aborting without sending input")
                now = time.monotonic()
                if now > deadline:
                    raise RuntimeError("Probe timed out")
                if now >= check:
                    if shutil.disk_usage(out).free < RESERVE or sum(1 for _ in out.rglob("MovieFrame*.png")) > limit:
                        raise RuntimeError("Disk or frame budget exceeded")
                    check = now + 1
                time.sleep(.05)
        finally:
            if game.poll() is None:
                game.kill()
    if game.returncode:
        raise RuntimeError(f"Game exit {game.returncode}. Inspect game.log")


def validate(out, seconds, fps):
    frames = sorted(out.rglob("MovieFrame*.png"))
    expected = round(seconds * fps)
    if len(frames) < 2 or abs(len(frames) - expected) > 3:
        raise ValueError(f"Expected about {expected} frames, got {len(frames)}. Check replay clock and capture support")
    for i, frame in enumerate(frames):
        if frame != frames[0].parent / f"MovieFrame{i:05d}.png" or frame.is_symlink():
            raise ValueError("Missing, linked or unexpected frame")
        with frame.open("rb") as f:
            header = f.read(24)
        if not header.startswith(b"\x89PNG\r\n\x1a\n") or header[16:24] != struct.pack(">II", 1200, 675):
            raise ValueError("Invalid frame dimensions")
    rows = [json.loads(line) for line in (out / "status.jsonl").read_text(encoding="utf-8-sig").splitlines() if line]
    if len(rows) < 2 or not math.isclose(float(rows[-1]["time"]), seconds, abs_tol=1 / fps + .001):
        raise ValueError("No complete replay on the requested simulation clock")
    return frames


def probe(exe, out, inputs, duration, fps, seed, option, timeout, keep_frames, report=None):
    exe, out, inputs = exe.resolve(), out.resolve(), inputs.resolve()
    args = command(exe, out, inputs, duration, fps, seed, option)
    if not 1 <= timeout <= 3600:
        raise ValueError("Choose a timeout between 1 and 3600 seconds")
    out.mkdir(parents=True, exist_ok=False)
    frames_cap = math.ceil(duration * fps) + 10
    if shutil.disk_usage(out).free < RESERVE + frames_cap * 4_000_000:
        raise RuntimeError("Insufficient space for temporary PNG frames")
    start = time.monotonic()
    (out / "launch.json").write_text(json.dumps(args), encoding="utf-8")
    with slot("render", report=report):
        render(args, out, timeout, frames_cap)
    frames = validate(out, duration, fps)
    clip = out / "probe.mp4"
    subprocess.run([str(BIN / "ffmpeg.exe"), "-nostdin", "-loglevel", "error", "-xerror", "-framerate", str(fps),
                    "-i", str(frames[0].parent / "MovieFrame%05d.png"), "-an", "-vf", "pad=1200:676",
                    "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "17", "-pix_fmt",
                    "yuv420p", "-movflags", "+faststart", str(clip)], check=True, timeout=timeout,
                   creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    decoded = subprocess.check_output([str(BIN / "ffprobe.exe"), "-v", "error", "-select_streams", "v:0",
                                      "-count_frames", "-show_entries", "stream=nb_read_frames", "-of",
                                      "csv=p=0", str(clip)], timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    if int(decoded.strip()) != len(frames):
        raise ValueError("Incomplete video")
    info = dict(mode="offscreen replay", frames=len(frames), fps=fps, seed=seed, duration=duration,
                elapsed_s=round(time.monotonic()-start, 2), foreground_observed=False, review_required=True)
    (out / "probe.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    if not keep_frames:
        for frame in frames:
            frame.unlink()
    print(clip, info)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "out", "inputs"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--fps", type=int, required=True, help="Match the game's replay tick rate")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--option", action="append", default=[])
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--keep-frames", action="store_true")
    probe(**vars(p.parse_args()))
