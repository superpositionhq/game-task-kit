"""Read a file the game is still writing, without making the game lose what it writes. Don't change this file.

Unreal's FFileHelper opens a status file alone for each row it adds. On Windows that has two sides: a read that meets a
write is refused, and a write that meets a read fails, so the game loses the row. A filter opportunistic lock (oplock)
solves the second one: Windows lets the game's open wait until the reader is done, less than a few milliseconds.
A read-handle oplock is not enough: Windows checks sharing before it breaks that one, and rows are lost under load.
"""
import ctypes
import os
import time

WAIT_S = 1.0  # longest a read waits for the game to let go of the file
SHARED = 7  # read, write and delete
REFUSALS = 8  # in a row: the game keeps the file open and shares it, so a plain read harms nothing


class _Oplock:
    """A filter oplock on `path`, asked for by a handle that may only read attributes and so is in nobody's way."""

    def __init__(self, path):
        pointer, number = ctypes.c_void_p, ctypes.c_uint32
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, number, number, pointer, number, number, pointer]
        k.CreateEventW.argtypes = [pointer, ctypes.c_int, ctypes.c_int, pointer]
        k.CreateFileW.restype = k.CreateEventW.restype = pointer
        k.DeviceIoControl.argtypes = [pointer, number, pointer, number, pointer, number, pointer, pointer]
        k.WaitForSingleObject.argtypes = [pointer, number]
        k.CloseHandle.argtypes = [pointer]
        self.handle = k.CreateFileW(str(path), 0x80, SHARED, None, 3, 0x40000000, None)
        if self.handle == pointer(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.event = k.CreateEventW(None, 1, 0, None)
        self.overlapped = (ctypes.c_size_t * 4)(0, 0, 0, self.event)
        done = k.DeviceIoControl(self.handle, 0x9005C, None, 0, None, 0, None, self.overlapped)
        self.held = not done and ctypes.get_last_error() == 997  # pending until somebody else opens the file

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.k.CloseHandle(self.handle)  # a waiting write goes on from here
        if self.held:
            self.k.WaitForSingleObject(self.event, 5000)
        self.k.CloseHandle(self.event)


def _bytes(path, tail):
    with open(path, "rb") as f:
        if tail:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail))
        return f.read()


def read(path, tail=None):
    """The file's bytes, or its last `tail` bytes. PermissionError when the game keeps it locked."""
    if os.name != "nt":
        return _bytes(path, tail)
    until, refused = time.monotonic() + WAIT_S, 0
    while True:
        with _Oplock(path) as lock:
            refused = 0 if lock.held else refused + 1
            if lock.held or refused > REFUSALS:
                try:
                    return _bytes(path, tail)
                except PermissionError:
                    if time.monotonic() >= until:
                        raise
        if time.monotonic() >= until:
            raise PermissionError(13, "still locked by the game", str(path))
        time.sleep(0.001)
