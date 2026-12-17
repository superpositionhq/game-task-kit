"""Cooperative machine slots. Windows releases abandoned mutexes when their owner exits."""
import contextlib
import ctypes
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

KINDS = {"headless", "build", "render", "desktop"}


class Busy(TimeoutError):
    pass


def memory():
    if os.name != "nt":
        return 32, 32
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64), ("free", ctypes.c_uint64),
                    ("rest", ctypes.c_uint64 * 5)]
    status = Status()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 16, 8
    return status.total / 2**30, status.free / 2**30


def gpu_free():
    """Best-effort free VRAM in MiB. Never open a console to get it."""
    if os.name != "nt":
        return None
    tool = shutil.which("nvidia-smi.exe", path=os.environ.get("PATH", ""))
    if tool:
        try:
            out = subprocess.check_output([tool, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                          stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                                          timeout=4, text=True)
            return min(map(int, out.splitlines()))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return None


@contextlib.contextmanager
def lock(name):
    """Try once. Windows names span sessions and kit copies."""
    if os.name == "nt":
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        k.CreateMutexW.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.ReleaseMutex.argtypes = k.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k.CreateMutexW(None, False, "Global\\TaskFromGame-" + name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            state = k.WaitForSingleObject(handle, 0)
            if state not in (0, 128, 258):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                yield state != 258
            finally:
                if state != 258:
                    k.ReleaseMutex(handle)
        finally:
            k.CloseHandle(handle)
    else:
        import fcntl
        with (Path(tempfile.gettempdir()) / ("task-kit-" + name)).open("a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True


def capacity(ram, cpus):
    return 2 if ram >= 24 and cpus >= 8 else 1


@contextlib.contextmanager
def slot(kind, timeout=1800, report=None, namespace="main"):
    if kind not in KINDS:
        raise ValueError("Unknown job type")
    until = time.monotonic() + timeout
    last = None
    while True:
        total, free = memory()
        n = capacity(total, os.cpu_count() or 1)
        # A build or a recorded play has exclusive access. One offscreen renderer
        # can coexist with one CPU-only replay on a sufficiently large machine.
        choices = [[0, 1]] if kind in ("build", "desktop") else [[i] for i in range(n)]
        reason = "other kit work"
        if free < (4 if kind == "build" else 2):
            reason = "low available RAM"
        else:
            for selection in choices:
                with contextlib.ExitStack() as held:
                    names = ["cpu-" + str(i) for i in selection]
                    if kind != "headless":
                        names.append("gpu")
                    if not all(held.enter_context(lock(namespace + "-" + key)) for key in names):
                        continue
                    if kind in ("render", "desktop"):
                        available = gpu_free()
                        if available is not None and available < 1536:
                            reason = "low available VRAM"
                            break
                    if report:
                        report("running", kind)
                    yield
                    return
        if report and reason != last:
            report("waiting", reason)
        last = reason
        remaining = until - time.monotonic()
        if remaining <= 0:
            raise Busy(f"{kind} timed out waiting for {reason}")
        time.sleep(min(remaining, 2))
