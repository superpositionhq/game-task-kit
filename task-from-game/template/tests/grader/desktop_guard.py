"""Guard the shared desktop without acknowledging dialogs or sending focus keys."""
import ctypes
from ctypes import wintypes as w
import time

INTERRUPTED = "DESKTOP_INTERRUPTED:"
NO_UDP = "-UDPMESSAGING_TRANSPORT_ENABLE=false"
# Unreal otherwise compiles every shader pipeline ahead in each play: 600 CPU seconds, and 31 s more before it exits.
NO_PRECACHE = "-dpcvars=r.PSOPrecaching=0"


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
