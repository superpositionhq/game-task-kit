"""The shared input tool (shared/win_real_input/play.py) with one more timeline row: wait for the game.

    [0.5, "wait", {"phase": "playing"}, 60]     wait until the last row of the status file says so, at most 60 s

The clock starts again at 0 after a wait, so the rows after it are timed from what happened in the game. A wait that
runs out is written down as not met and the play goes on: one missed control costs only its own check. Same command line
as play.py; the status file is status.jsonl beside the output folder, and what was waited for is in waits.jsonl there.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "shared" / "win_real_input"))
sys.path.insert(1, str(HERE))
os.environ.setdefault("REAL_INPUT_GPU", "")  # optional GPU filter; DXGI DX12 check below supports AMD, Intel and NVIDIA

import play  # noqa: E402
from grade import CANDIDATE_CRASH_EXIT, rows_of  # noqa: E402
from desktop_guard import Desktop, Interrupted, NO_PRECACHE, NO_UDP, preflight_desktop_capture  # noqa: E402
import focus_probe  # noqa: E402
import job_slots  # noqa: E402
import winbox  # noqa: E402

DXGI_ADAPTER_FLAG_SOFTWARE = job_slots.DXGI_ADAPTER_FLAG_SOFTWARE
MICROSOFT_BASIC_RENDER_VENDOR = job_slots.MICROSOFT_BASIC_RENDER_VENDOR
NVIDIA_VENDOR_ID = job_slots.NVIDIA_VENDOR_ID
_is_hardware_dx12_adapter = job_slots._is_hardware_dx12_adapter


def enumerate_dx12_hardware_adapters():
    return job_slots.enumerate_dx12_hardware_adapters()


def dx12_ready():
    return bool(enumerate_dx12_hardware_adapters())

CandidateCrash = getattr(play, "CandidateCrash", type("CandidateCrash", (RuntimeError,), {}))

guard = None

real = {name: getattr(play, name) for name in ("load_timeline", "wait_until", "act", "session_hop")}
clock = {"late": 0.0, "game": None, "video": None, "limits": 0.0, "folder": None}


def gpu_check(out):
    """Verify a non-software DirectX 12 hardware adapter via DXGI (nvidia-smi strictly optional)."""
    out = Path(out)
    adapters = enumerate_dx12_hardware_adapters()
    if not adapters:
        (out / "gpu.txt").write_text("No hardware DirectX 12 adapter available\n", encoding="utf-8")
        raise RuntimeError("Hardware DX12 device unavailable")
    lines = [f"{a['description']} (vendor=0x{a['vendor_id']:04x}, vram_mb={a['vram_mb']})" for a in adapters]
    if any(a["vendor_id"] == NVIDIA_VENDOR_ID for a in adapters):
        smi = shutil.which("nvidia-smi") or shutil.which("nvidia-smi.exe") or r"C:\Windows\System32\nvidia-smi.exe"
        if smi and Path(smi).is_file():
            try:
                gpu = subprocess.run(
                    [smi, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=30,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if gpu.returncode == 0 and gpu.stdout.strip():
                    lines.append(gpu.stdout.strip())
            except (OSError, subprocess.TimeoutExpired):
                pass
    (out / "gpu.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_timeline(path):
    """Rows timed from the last wait become rows on one clock. The tool's own checks still read every other row."""
    out, base, last = [], 0.0, 0.0
    for at, action, *values in json.loads(Path(path).read_text(encoding="utf-8")):
        if not isinstance(at, (int, float)) or not math.isfinite(at) or at < last:
            raise ValueError("times go up, and start again at 0 after a wait")
        last = at
        if action == "wait":
            wanted, limit = values
            if not isinstance(wanted, dict) or not wanted or not 0 < limit <= 600:
                raise ValueError('a wait is [time, "wait", {"field": value}, seconds (at most 600)]')
            clock["limits"] += limit
        out.append([base + at, action, *values])
        if action == "wait":
            base, last = base + at, 0.0
    with tempfile.TemporaryDirectory() as folder:
        plain = Path(folder) / "timeline.json"
        plain.write_text(json.dumps([row for row in out if row[1] not in ("wait", "focus_loss")]), encoding="utf-8")
        real["load_timeline"](plain)
    if any(row[1] == "focus_loss" for row in out):
        clock["limits"] += sum(focus_probe.validate(out)) + 2
    return out


def guarded_wait(target, game, video):
    # Also monitor gaps between events, status waits and the tail of the video.
    while guard and guard.hwnd:
        now = time.monotonic()
        real["wait_until"](min(target, now + .1), game, video)
        guard.check()
        if time.monotonic() >= target:
            return
    real["wait_until"](target, game, video)


def wait_until(target, game, video=None):
    clock["game"], clock["video"] = game, video
    guarded_wait(target + clock["late"], game, video)


def act(action, values, window, out):
    if guard:
        guard.check()
    if action == "focus_loss":
        if not guard or guard.hwnd != int(window):
            raise Interrupted("focus probe requires the guarded game")
        start = time.monotonic()
        evidence = focus_probe.transfer(guard, values[0])
        (Path(out) / "focus-loss.json").write_text(json.dumps(evidence), encoding="utf-8")
        clock["late"] += time.monotonic() - start
        return
    if action != "wait":
        return real["act"](action, values, window, out)
    wanted, limit = values
    folder, start, met = Path(out).parent, time.monotonic(), False
    while not met and time.monotonic() - start < limit:
        rows = rows_of(folder / "status.jsonl", 65536)
        met = bool(rows) and all(rows[-1].get(k) == v for k, v in wanted.items())
        if not met:
            guarded_wait(time.monotonic() + 0.1, clock["game"], clock["video"])
    waited = time.monotonic() - start
    clock["late"] += waited
    with (folder / "waits.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"wait": wanted, "met": met, "waited_s": round(waited, 2)}) + "\n")


def _consume_winbox_flags(argv):
    """Strip winbox launcher flags before play.main() parses arguments and apply them to env."""
    cleaned = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--no-winbox":
            os.environ[winbox.DISABLE_ENV] = "1"
            i += 1
        elif arg == "--winbox-scope" and i + 1 < len(argv):
            os.environ["GRADER_WINBOX_SCOPE"] = argv[i + 1]
            i += 2
        else:
            cleaned.append(arg)
            i += 1
    return cleaned


def session_hop(argv, timeout):
    forwarded = list(argv)
    if winbox.is_disabled():
        forwarded = ["--no-winbox", *forwarded]
    elif winbox.is_enabled():
        forwarded = ["--winbox-scope", winbox.scope_sid(), *forwarded]
    return real["session_hop"](forwarded, timeout + clock["limits"])


def wrap_game_for_winbox(args):
    """Wrap the candidate game invocation inside winbox when Windows isolation is active."""
    args.game_args = [NO_UDP, NO_PRECACHE, *args.game_args]
    if not winbox.is_enabled():
        return
    winbox_script = os.path.abspath(winbox.__file__)
    if any(str(a) == winbox_script for a in args.game_args):
        return
    orig_game = Path(args.game).resolve()
    pkg_root = winbox.prepare_packaged_root(orig_game)
    out_dir = Path(args.output).resolve()
    writable = [out_dir, out_dir.parent]
    prefix = winbox.prefix_for_windows(
        cwd=orig_game.parent,
        project=pkg_root,
        writable=writable,
        reacl_project=False,
    )
    args.game = Path(prefix[0])
    args.game_args = [*prefix[1:], str(orig_game), *args.game_args]


play.load_timeline, play.wait_until, play.act, play.session_hop = load_timeline, wait_until, act, session_hop
play.gpu_check = gpu_check
play.__file__ = str(Path(__file__).resolve())  # a play started again on the desktop starts this file again


def protected_display(args, events):
    global guard
    guard = Desktop(play.xdo)
    if not guard.unlocked():
        raise Interrupted("desktop locked or unavailable")
    preflight_desktop_capture()
    guard.install(play)
    wrap_game_for_winbox(args)
    try:
        return original_display(args, events)
    except Interrupted:
        # The shared tool has stopped capture. Never export a partial desktop video.
        (args.output / "window.webm").unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    sys.argv[1:] = _consume_winbox_flags(sys.argv[1:])
    original_display = play.with_display
    play.with_display = protected_display
    try:
        play.main()
    except CandidateCrash as error:
        sys.stderr.write(f"play: {error}\n")
        sys.exit(CANDIDATE_CRASH_EXIT)
