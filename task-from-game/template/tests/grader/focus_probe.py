"""One explicitly scheduled, input-free live focus transfer. No external target handles."""
import ctypes
from ctypes import wintypes as w
from contextlib import contextmanager
import os
import json
import math
import time

from desktop_guard import Interrupted


def validate(events):
    held = set()
    seen = False
    for _, action, *args in events:
        if action in ("keydown", "mousedown"):
            held.add((action[:-4], str(args[0])))
        elif action in ("keyup", "mouseup"):
            held.discard((action[:-2], str(args[0])))
        elif action == "focus_loss":
            if seen or held or len(args) != 1 or type(args[0]) not in (float, int) or not .25 <= args[0] <= 3:
                raise ValueError("One focus_loss per play, 0.25 to 3 seconds, release all controls first")
            seen = True
            yield args[0]


@contextmanager
def helper(user):
    # A non-overlapping top-level STATIC on this thread. Show without activation.
    create = user.CreateWindowExW
    create.restype = w.HWND
    create.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user.DestroyWindow.argtypes = [w.HWND]
    user.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
    user.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
    user.DispatchMessageW.restype = ctypes.c_ssize_t
    left = user.GetSystemMetrics(76) - 16  # SM_XVIRTUALSCREEN
    SS_NOTIFY = 0x100
    hwnd = create(0x80, "STATIC", "Verifier focus probe", 0x80000000 | SS_NOTIFY, left, 0, 1, 1,
                  None, None, None, None)
    if not hwnd:
        raise Interrupted("could not create focus helper")
    try:
        user.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        yield hwnd
    finally:
        user.DestroyWindow(hwnd)


def pump(user, hwnd):
    msg = w.MSG()
    for _ in range(32):
        if not user.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, 1):
            break
        user.DispatchMessageW(ctypes.byref(msg))


def transfer(guard, seconds):
    """Windows can refuse activation. Never force it or retry against a third window."""
    if not guard.recording:
        raise Interrupted("focus probe requires live capture")
    guard.check()
    u = guard.user
    samples = 0
    with helper(u) as hwnd:
        def observe(expected):
            nonlocal samples
            pump(u, hwnd)
            guard._surface()
            if guard.xdo.pid_of(hwnd) != os.getpid() or not u.IsWindowVisible(hwnd):
                raise Interrupted("focus helper changed")
            if u.GetForegroundWindow() != expected:
                raise Interrupted("unexpected foreground during focus probe")
            samples += 1

        observe(guard.hwnd)
        if not u.SetForegroundWindow(hwnd):
            raise Interrupted("Windows refused focus helper")
        observe(hwnd)
        start = time.monotonic()
        while time.monotonic() < start + seconds:
            time.sleep(.02)
            observe(hwnd)
        observe(hwnd)
        end = time.monotonic()
        if end - start > seconds + .25:
            raise Interrupted("focus probe timing overrun")
        if not u.SetForegroundWindow(guard.hwnd):
            raise Interrupted("Windows refused return to game")
        observe(guard.hwnd)
    guard.check()
    return dict(game_hwnd=guard.hwnd, game_pid=guard.pid, helper_hwnd=hwnd, helper_pid=os.getpid(),
                requested_s=seconds, lost_monotonic_s=start, return_requested_monotonic_s=end,
                restored_monotonic_s=time.monotonic(), samples=samples)


def interval(folder, expected):
    """Return the observed stable absence interval in seconds from the recording start."""
    window = folder / "window"
    info = json.loads((window / "focus-loss.json").read_text(encoding="utf-8"))
    events = [json.loads(s) for s in (window / "input.jsonl").read_text(encoding="utf-8").splitlines()]
    start = events[0]
    actions = [row["args"] for row in events if row["event"] == "focus_loss"]
    a, b, c = (info[k] - start["monotonic_s"] for k in
               ("lost_monotonic_s", "return_requested_monotonic_s", "restored_monotonic_s"))
    if (start["event"] != "start" or int(start["window"]) != info["game_hwnd"]
            or info["game_hwnd"] == info["helper_hwnd"] or info["game_pid"] == info["helper_pid"]
            or actions != [[expected]] or info["requested_s"] != expected or info["samples"] < 4
            or not 0 <= a < b <= c or not math.isfinite(c)
            or not expected - .001 <= b - a <= expected + .251):
        raise ValueError("Invalid focus transfer evidence")
    return a, b
