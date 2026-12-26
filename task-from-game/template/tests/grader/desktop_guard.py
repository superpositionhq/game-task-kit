"""Guard the shared desktop without acknowledging dialogs or sending focus keys."""
import ctypes
from ctypes import wintypes as w
import json
import math
import os
from pathlib import Path
import time

INTERRUPTED = "DESKTOP_INTERRUPTED:"
NO_UDP = "-UDPMESSAGING_TRANSPORT_ENABLE=false"
# Unreal otherwise compiles every shader pipeline ahead in each play: 600 CPU seconds, and 31 s more before it exits.
NO_PRECACHE = "-dpcvars=r.PSOPrecaching=0"

SKIP_PREFLIGHT_ENV = "GRADER_SKIP_DESKTOP_PREFLIGHT"
DEFAULT_BLACK_CHANNEL_THRESHOLD = 8
DEFAULT_MIN_NON_BLACK_RATIO = 0.001
_MAX_ANALYZED_PIXELS = 65536
_SM_CXSCREEN = 0
_SM_CYSCREEN = 1
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_BI_RGB = 0
_DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


def _is_windows():
    return os.name == "nt"


def desktop_preflight_disabled(env=None):
    source = os.environ if env is None else env
    return (source.get(SKIP_PREFLIGHT_ENV) or "").strip().lower() in ("1", "true", "yes")


def check_desktop_frame_non_black(
    raw_bgra,
    width,
    height,
    *,
    channel_threshold=DEFAULT_BLACK_CHANNEL_THRESHOLD,
    min_non_black_ratio=DEFAULT_MIN_NON_BLACK_RATIO,
):
    """Inspect a 32-bit BGRA desktop frame and reject solid-black or near-black captures."""
    if not isinstance(width, int) or isinstance(width, bool) or not isinstance(height, int) or isinstance(height, bool):
        raise ValueError(f"invalid desktop frame dimensions: {width!r}x{height!r}")
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid desktop frame dimensions: {width}x{height}")
    data = raw_bgra if isinstance(raw_bgra, (bytes, bytearray)) else bytes(raw_bgra)
    expected = width * height * 4
    if len(data) != expected:
        raise ValueError(f"expected {expected} BGRA bytes for {width}x{height}, got {len(data)}")

    # Compute exact maximum RGB channel across all pixels (ignoring alpha).
    max_channel = max(max(data[0::4]), max(data[1::4]), max(data[2::4]))

    total_pixels = width * height
    stride = 1 if total_pixels <= _MAX_ANALYZED_PIXELS else math.ceil(total_pixels / _MAX_ANALYZED_PIXELS)
    while stride > 1 and math.gcd(stride, width) != 1:
        stride += 1
    step = stride * 4
    bs, gs, rs = data[0::step], data[1::step], data[2::step]
    sampled = len(bs)

    non_black = 0
    sum_luma = 0.0
    sum_luma_sq = 0.0
    for b, g, r in zip(bs, gs, rs):
        if r > channel_threshold or g > channel_threshold or b > channel_threshold:
            non_black += 1
        luma = 0.299 * r + 0.587 * g + 0.114 * b
        sum_luma += luma
        sum_luma_sq += luma * luma

    mean_luma = sum_luma / sampled
    luma_variance = max(0.0, (sum_luma_sq / sampled) - (mean_luma * mean_luma))
    non_black_ratio = non_black / sampled
    ok = (max_channel > channel_threshold) and (non_black_ratio >= min_non_black_ratio)
    return {
        "ok": ok,
        "width": width,
        "height": height,
        "sampled_pixels": sampled,
        "max_channel": int(max_channel),
        "non_black_pixels": non_black,
        "non_black_ratio": round(non_black_ratio, 6),
        "mean_luma": round(mean_luma, 4),
        "luma_variance": round(luma_variance, 4),
        "channel_threshold": int(channel_threshold),
        "min_non_black_ratio": float(min_non_black_ratio),
    }


def capture_desktop_frame_gdi():
    """Capture a single 32-bit BGRA frame from the composed Windows desktop via pure-stdlib GDI."""
    if not _is_windows():
        raise RuntimeError("GDI desktop capture is only available on Windows")
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)

    user.GetSystemMetrics.argtypes = [ctypes.c_int]
    user.GetSystemMetrics.restype = ctypes.c_int
    user.GetDC.argtypes = [ctypes.c_void_p]
    user.GetDC.restype = ctypes.c_void_p
    user.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user.ReleaseDC.restype = ctypes.c_int

    gdi.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi.DeleteDC.restype = ctypes.c_int
    gdi.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi.SelectObject.restype = ctypes.c_void_p
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi.DeleteObject.restype = ctypes.c_int
    gdi.BitBlt.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32,
    ]
    gdi.BitBlt.restype = ctypes.c_int
    gdi.GetDIBits.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), ctypes.c_uint32,
    ]
    gdi.GetDIBits.restype = ctypes.c_int

    width = int(user.GetSystemMetrics(_SM_CXSCREEN))
    height = int(user.GetSystemMetrics(_SM_CYSCREEN))
    if width <= 0 or height <= 0:
        raise RuntimeError(f"no active display geometry ({width}x{height})")

    screen_dc = user.GetDC(None)
    if not screen_dc:
        raise RuntimeError("GetDC(None) failed (missing display device or non-interactive desktop session)")
    try:
        mem_dc = gdi.CreateCompatibleDC(screen_dc)
        if not mem_dc:
            raise RuntimeError("CreateCompatibleDC failed")
        try:
            bitmap = gdi.CreateCompatibleBitmap(screen_dc, width, height)
            if not bitmap:
                raise RuntimeError("CreateCompatibleBitmap failed")
            try:
                old_obj = gdi.SelectObject(mem_dc, bitmap)
                if not old_obj:
                    raise RuntimeError("SelectObject failed")
                try:
                    copied = gdi.BitBlt(mem_dc, 0, 0, width, height, screen_dc, 0, 0, _SRCCOPY | _CAPTUREBLT)
                    if not copied:
                        copied = gdi.BitBlt(mem_dc, 0, 0, width, height, screen_dc, 0, 0, _SRCCOPY)
                    if not copied:
                        raise RuntimeError("BitBlt failed (cannot read desktop surface)")
                finally:
                    gdi.SelectObject(mem_dc, old_obj)

                bmi = _BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = width
                bmi.bmiHeader.biHeight = -height
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = _BI_RGB
                buf = ctypes.create_string_buffer(width * height * 4)
                lines = gdi.GetDIBits(mem_dc, bitmap, 0, height, buf, ctypes.byref(bmi), _DIB_RGB_COLORS)
                if lines != height:
                    raise RuntimeError(f"GetDIBits returned {lines} of {height} scanlines")
                return buf.raw, width, height
            finally:
                gdi.DeleteObject(bitmap)
        finally:
            gdi.DeleteDC(mem_dc)
    finally:
        user.ReleaseDC(None, screen_dc)


def _write_preflight_diagnostic(artifacts_dir, payload):
    if artifacts_dir is None:
        return
    try:
        dest = Path(artifacts_dir)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "desktop-preflight.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass


def preflight_desktop_capture(
    *,
    enabled=True,
    capture_fn=None,
    artifacts_dir=None,
    channel_threshold=DEFAULT_BLACK_CHANNEL_THRESHOLD,
    min_non_black_ratio=DEFAULT_MIN_NON_BLACK_RATIO,
    env=None,
):
    """Fail-fast check that Windows desktop capture yields a non-black frame before build/play."""
    if not enabled or desktop_preflight_disabled(env):
        return {"ok": True, "mode": "skipped"}
    if capture_fn is None and not _is_windows():
        return {"ok": True, "mode": "non-windows"}
    capture = capture_desktop_frame_gdi if capture_fn is None else capture_fn
    mode = "gdi" if capture_fn is None else "injected"
    try:
        raw_bgra, width, height = capture()
    except Exception as exc:
        _write_preflight_diagnostic(artifacts_dir, {"ok": False, "mode": mode, "error": str(exc)})
        raise RuntimeError(
            f"Desktop capture preflight failed: unable to capture desktop frame ({exc}); "
            "aborting before build/play"
        ) from exc
    metrics = check_desktop_frame_non_black(
        raw_bgra,
        width,
        height,
        channel_threshold=channel_threshold,
        min_non_black_ratio=min_non_black_ratio,
    )
    result = {"mode": mode, **metrics}
    _write_preflight_diagnostic(artifacts_dir, result)
    if not metrics["ok"]:
        raise RuntimeError(
            "Desktop capture preflight failed: captured frame is solid black "
            "(missing display device or non-interactive desktop session; "
            f"{width}x{height}, max_channel={metrics['max_channel']}, "
            f"non_black_ratio={metrics['non_black_ratio']:.6f}, "
            f"mean_luma={metrics['mean_luma']:.2f}); aborting before build/play"
        )
    return result


class Interrupted(RuntimeError):
    def __init__(self, why):
        super().__init__(INTERRUPTED + " " + why)


class Desktop:
    """Only the game window selected from the launched process tree may receive input."""

    def __init__(self, xdo):
        self.xdo = xdo
        self.user = u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.restype = w.HWND
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        u.IsIconic.argtypes = [w.HWND]
        u.WindowFromPoint.argtypes = [w.POINT]
        u.WindowFromPoint.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetAncestor.restype = w.HWND
        u.OpenInputDesktop.restype = w.HANDLE
        u.CloseDesktop.argtypes = [w.HANDLE]
        u.GetUserObjectInformationW.argtypes = [w.HANDLE, w.INT, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
        self.dwm = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
        self.dwm.argtypes = [w.HWND, w.DWORD, w.LPVOID, w.DWORD]
        # Windows lets no program take the focus for 200 s after any input, so each play after the first never got it.
        u.SystemParametersInfoW.argtypes = [w.UINT, w.UINT, w.LPVOID, w.UINT]
        u.SystemParametersInfoW(0x2001, 0, None, 0)  # SPI_SETFOREGROUNDLOCKTIMEOUT
        self.hwnd = self.pid = None
        self.recording = False

    def unlocked(self):
        handle = self.user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
        if not handle:
            return False
        try:
            name, count = ctypes.create_unicode_buffer(256), w.DWORD()
            return bool(self.user.GetUserObjectInformationW(handle, 2, name, ctypes.sizeof(name),
                                                            ctypes.byref(count)) and name.value.lower() == "default")
        finally:
            self.user.CloseDesktop(handle)

    def covered(self):
        # EnumWindows returns visible windows in front-to-back order. Ignore minimized and
        # DWM-cloaked windows, including apps parked on another virtual desktop.
        for other in self.xdo.windows():
            if other == self.hwnd:
                return False
            if self.user.IsIconic(other):
                continue
            rect, hidden = w.RECT(), w.DWORD()
            if not self.user.GetWindowRect(other, ctypes.byref(rect)):
                continue
            if max(rect.left, 0) >= min(rect.right, 1200) or max(rect.top, 0) >= min(rect.bottom, 675):
                continue
            if self.dwm(other, 14, ctypes.byref(hidden), ctypes.sizeof(hidden)) == 0 and hidden.value:
                continue
            return True
        return True  # game no longer visible

    def _surface(self):
        if not self.unlocked():
            raise Interrupted("desktop locked or unavailable")
        if not self.hwnd or not self.pid or self.xdo.pid_of(self.hwnd) != self.pid or self.user.IsIconic(self.hwnd):
            raise Interrupted("game window changed")
        if self.recording and (self.xdo.geometry(self.hwnd) != (0, 0, 1200, 675) or self.covered()):
            raise Interrupted("capture area moved or covered")

    def check(self, click=False):
        Desktop._surface(self)
        if self.user.GetForegroundWindow() != self.hwnd:
            raise Interrupted("game lost focus")
        if click:
            pt = w.POINT()
            if not self.user.GetCursorPos(ctypes.byref(pt)):
                raise Interrupted("pointer position unavailable")
            target = self.user.WindowFromPoint(pt)
            if not target or self.user.GetAncestor(target, 2) != self.hwnd:
                raise Interrupted("pointer outside game")

    def focus(self, hwnd, timeout=3.0):
        if self.hwnd is None:
            self.hwnd, self.pid = hwnd, self.xdo.pid_of(hwnd)
            if not self.pid or not self.unlocked():
                raise Interrupted("game desktop unavailable")
            # A single ordinary activation at startup. Never tap Alt, join input
            # queues, click a popup or reclaim focus after an interruption.
            if self.user.GetForegroundWindow() != hwnd:
                self.user.SetForegroundWindow(hwnd)
            end = time.monotonic() + timeout
            while self.user.GetForegroundWindow() != hwnd and time.monotonic() < end:
                time.sleep(.1)
        if hwnd != self.hwnd:
            raise Interrupted("unexpected focus target")
        self.check()
        return True

    def install(self, play):
        xdo = self.xdo
        send, fit = xdo.send, play.fit_window

        def guarded_send(*events):
            # MOUSEEVENTF_MOVE alone does not click. Check again between a move and a click.
            self.check(any(e.type == xdo.INPUT_MOUSE and e.mi.dwFlags & 0x1ffe for e in events))
            if self.user.GetForegroundWindow() != self.hwnd:
                raise Interrupted("focus changed before input")
            try:
                return send(*events)
            except OSError as error:
                raise Interrupted("Windows refused game input") from error

        def preflight(window, out):
            fit(window, out)
            self.recording = True
            # Let short-lived overlays disappear before capture. No inputs while waiting.
            deadline, clear = time.monotonic() + 6, 0
            while clear < 5:
                try:
                    self.check()
                    clear += 1
                except Interrupted:
                    if time.monotonic() >= deadline or not self.unlocked():
                        raise
                    clear = 0
                if clear == 5:
                    break
                time.sleep(.1)

        xdo.focus, xdo.send, play.fit_window = self.focus, guarded_send, preflight
