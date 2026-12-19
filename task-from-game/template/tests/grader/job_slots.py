"""Cooperative machine slots and DXGI DirectX 12 hardware queries.

Windows releases abandoned mutexes when their owner exits.
"""
import contextlib
import ctypes
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

KINDS = {"headless", "build", "render", "desktop"}

DXGI_ADAPTER_FLAG_SOFTWARE = 0x2
MICROSOFT_BASIC_RENDER_VENDOR = 0x1414
NVIDIA_VENDOR_ID = 0x10DE
D3D_FEATURE_LEVEL_11_0 = 0xB000
DXGI_MEMORY_SEGMENT_GROUP_LOCAL = 0

IID_IDXGIFactory1 = "770aae78-f26f-4dba-a829-253c83d1b387"
IID_IDXGIAdapter3 = "645967a4-1392-4310-a798-8053ce3e93fd"
IID_ID3D12Device = "189819f1-1db6-4b57-be54-1821339b85f7"


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("Description", ctypes.c_wchar * 128),
        ("VendorId", ctypes.c_uint32),
        ("DeviceId", ctypes.c_uint32),
        ("SubSysId", ctypes.c_uint32),
        ("Revision", ctypes.c_uint32),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", _LUID),
        ("Flags", ctypes.c_uint32),
    ]


class _DXGI_QUERY_VIDEO_MEMORY_INFO(ctypes.Structure):
    _fields_ = [
        ("Budget", ctypes.c_uint64),
        ("CurrentUsage", ctypes.c_uint64),
        ("AvailableForReservation", ctypes.c_uint64),
        ("CurrentReservation", ctypes.c_uint64),
    ]


class Busy(TimeoutError):
    pass


def _is_hardware_dx12_adapter(vendor_id, flags):
    """True for any non-software hardware adapter (AMD, Intel, NVIDIA, or virtual hardware GPU)."""
    return not (flags & DXGI_ADAPTER_FLAG_SOFTWARE) and vendor_id != MICROSOFT_BASIC_RENDER_VENDOR


def enumerate_dx12_hardware_adapters():
    """Return hardware DirectX 12 adapters via DXGI + D3D12CreateDevice (feature level 11_0).

    Each entry is {'vendor_id': int, 'description': str, 'vram_mb': int, 'free_vram_mb': int | None}.
    Software WARP / Microsoft Basic Render adapters are rejected.
    """
    if os.name != "nt":
        return []
    ptr = ctypes.c_void_p

    def method(obj, slot, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ptr, *args)(table[slot])

    dxgi = ctypes.OleDLL("dxgi")
    dxgi.CreateDXGIFactory1.argtypes = [ctypes.c_char_p, ctypes.POINTER(ptr)]
    dxgi.CreateDXGIFactory1.restype = ctypes.c_long
    d3d12 = ctypes.WinDLL("d3d12")
    d3d12.D3D12CreateDevice.argtypes = [ptr, ctypes.c_uint32, ctypes.c_char_p, ptr]
    d3d12.D3D12CreateDevice.restype = ctypes.c_long

    factory = ptr()
    factory_iid = uuid.UUID(IID_IDXGIFactory1).bytes_le
    if dxgi.CreateDXGIFactory1(factory_iid, ctypes.byref(factory)) < 0 or not factory:
        return []
    adapter3_iid = uuid.UUID(IID_IDXGIAdapter3).bytes_le
    device_iid = uuid.UUID(IID_ID3D12Device).bytes_le
    found = []
    try:
        for index in range(128):
            adapter = ptr()
            if method(factory, 12, ctypes.c_uint, ctypes.POINTER(ptr))(factory, index, ctypes.byref(adapter)) < 0:
                break
            try:
                desc = _DXGI_ADAPTER_DESC1()
                if method(adapter, 10, ctypes.POINTER(_DXGI_ADAPTER_DESC1))(adapter, ctypes.byref(desc)) < 0:
                    continue
                if not _is_hardware_dx12_adapter(desc.VendorId, desc.Flags):
                    continue
                if d3d12.D3D12CreateDevice(adapter, D3D_FEATURE_LEVEL_11_0, device_iid, None) < 0:
                    continue
                free_vram_mb = None
                adapter3 = ptr()
                if method(adapter, 0, ctypes.c_char_p, ctypes.POINTER(ptr))(adapter, adapter3_iid, ctypes.byref(adapter3)) >= 0 and adapter3:
                    try:
                        mem = _DXGI_QUERY_VIDEO_MEMORY_INFO()
                        if method(adapter3, 14, ctypes.c_uint32, ctypes.c_uint32,
                                  ctypes.POINTER(_DXGI_QUERY_VIDEO_MEMORY_INFO))(
                            adapter3, 0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, ctypes.byref(mem)
                        ) >= 0 and mem.Budget > 0:
                            avail_bytes = max(0, int(mem.Budget) - int(mem.CurrentUsage))
                            free_vram_mb = avail_bytes // (1024 * 1024)
                    finally:
                        method(adapter3, 2)(adapter3)
                found.append({
                    "vendor_id": int(desc.VendorId),
                    "description": desc.Description.strip(),
                    "vram_mb": int(desc.DedicatedVideoMemory // (1024 * 1024)),
                    "free_vram_mb": free_vram_mb,
                })
            finally:
                method(adapter, 2)(adapter)
    finally:
        method(factory, 2)(factory)
    return found


def dx12_ready():
    """True when at least one non-software DirectX 12 hardware adapter is available."""
    try:
        return bool(enumerate_dx12_hardware_adapters())
    except OSError:
        return False


def _nvidia_smi_free_vram():
    """Optional NVIDIA fallback when DXGI video memory budget info is unavailable."""
    tool = shutil.which("nvidia-smi.exe", path=os.environ.get("PATH", "")) or shutil.which("nvidia-smi")
    if not tool:
        return None
    try:
        out = subprocess.check_output(
            [tool, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=4,
            text=True,
        )
        values = [int(line.strip()) for line in out.splitlines() if line.strip()]
        return min(values) if values else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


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
    """Best-effort free VRAM in MiB via DXGI, with nvidia-smi strictly optional on NVIDIA GPUs."""
    if os.name != "nt":
        return None
    adapters = []
    try:
        adapters = enumerate_dx12_hardware_adapters()
    except (OSError, ValueError, RuntimeError):
        adapters = []
    free_readings = [a["free_vram_mb"] for a in adapters if a.get("free_vram_mb") is not None]
    if free_readings:
        return max(free_readings)
    if any(a.get("vendor_id") == NVIDIA_VENDOR_ID for a in adapters):
        return _nvidia_smi_free_vram()
    if not adapters:
        return _nvidia_smi_free_vram()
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
