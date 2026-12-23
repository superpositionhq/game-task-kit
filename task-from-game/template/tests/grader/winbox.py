"""Windows x64 restricted-token + Low-IL + kill-on-close Job Object candidate isolation.

Ensures untrusted candidate code (build/package steps and packaged game executables)
runs without read/write access to private grader files or verifier logs:
- Explicit ctypes argtypes/restype on every Win32 API for 64-bit handle safety.
- CreateRestrictedToken denying Administrators (S-1-5-32-544), restricting to standard
  OS/interactive/Restricted-Code SIDs + per-run scope SID + LogonSID, and setting
  Low Integrity Level (S-1-16-4096).
- Kill-on-close Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) bound at process creation
  via PROC_THREAD_ATTRIBUTE_JOB_LIST.
- CreateProcessAsUserW with EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
  safe std-handle forwarding via STARTF_USESTDHANDLES + PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
  and COMSPEC /d /c wrapping for .bat/.cmd entry points.
- File-safe SDDL ('OICI' on directories, '' on files) and fail-closed ACL preflight probe.

Set WINBOX_DISABLE=1 to opt out during non-elevated local development runs.
"""
import argparse
import ctypes as c
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

P, D, W, ref = c.c_void_p, c.c_uint32, c.c_wchar_p, c.byref

STARTF_USESTDHANDLES = 0x00000100
HANDLE_FLAG_INHERIT = 0x00000001
CREATE_UNICODE_ENVIRONMENT = 0x00000400
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
WAIT_TIMEOUT = 0x00000102
EXIT_TIMEOUT = 124
EXIT_SETUP_FAIL = 125

ACL_MASKS = {"F": "FA", "M": "0x1301bf", "RX": "0x1200a9"}
READONLY_SKIP_DIRS = frozenset({"Binaries", "Intermediate"})
DISABLE_ENV = "WINBOX_DISABLE"

SAFE_WIN_ENV = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "SYSTEMDRIVE",
    "PATH",
    "PATHEXT",
    "UE_ROOT",
    "UNREAL_ENGINE_ROOT",
    "OS",
    "LANG",
    "SDL_VIDEO_DRIVER",
    "SDL_AUDIO_DRIVER",
    "UE_SDL_VIDEODRIVER",
    "VK_ICD_FILENAMES",
    "VK_DRIVER_FILES",
    "NVIDIA_DRIVER_CAPABILITIES",
    "AMD_VULKAN_ICD",
)

BLOCKED_ENV_PREFIXES = (
    "GRADER_",
    "VERIFIER_",
    "SOL_",
    "AWS_",
    "AZURE_",
    "GCP_",
    "HF_",
)

BLOCKED_ENV_SUBSTRINGS = (
    "API_KEY",
    "SECRET",
    "ACCESS_TOKEN",
    "AUTH_TOKEN",
    "PASSWORD",
    "CREDENTIAL",
)

DIR_OUTPUT_FLAGS = (
    "-outputdir=",
    "-out=",
    "--out=",
    "-archivedirectory=",
    "-localdatacachepath=",
)

FILE_OUTPUT_FLAGS = (
    "-tracefile=",
    "-abslog=",
    "-status=",
    "-statusfile=",
    "-probe=",
    "-events=",
)

_SCOPE_CACHE = None


class StartupInfoExW(c.Structure):
    """Windows x64 STARTUPINFOEXW layout (112 bytes; dwFlags @ 60, hStdInput @ 80, lpAttributeList @ 104)."""

    _fields_ = [
        ("cb", D),
        ("lpReserved", W),
        ("lpDesktop", W),
        ("lpTitle", W),
        ("dwX", D),
        ("dwY", D),
        ("dwXSize", D),
        ("dwYSize", D),
        ("dwXCountChars", D),
        ("dwYCountChars", D),
        ("dwFillAttribute", D),
        ("dwFlags", D),
        ("wShowWindow", c.c_ushort),
        ("cbReserved2", c.c_ushort),
        ("lpReserved2", P),
        ("hStdInput", P),
        ("hStdOutput", P),
        ("hStdError", P),
        ("lpAttributeList", P),
    ]


class ProcessInfo(c.Structure):
    """Windows x64 PROCESS_INFORMATION layout (24 bytes)."""

    _fields_ = [
        ("hProcess", P),
        ("hThread", P),
        ("dwProcessId", D),
        ("dwThreadId", D),
    ]


class SidAndAttributes(c.Structure):
    """Windows x64 SID_AND_ATTRIBUTES layout (16 bytes)."""

    _fields_ = [("Sid", P), ("Attributes", D)]


class IoCounters(c.Structure):
    _fields_ = [
        ("ReadOperationCount", c.c_uint64),
        ("WriteOperationCount", c.c_uint64),
        ("OtherOperationCount", c.c_uint64),
        ("ReadTransferCount", c.c_uint64),
        ("WriteTransferCount", c.c_uint64),
        ("OtherTransferCount", c.c_uint64),
    ]


class JobBasicLimitInfo(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_int64),
        ("PerJobUserTimeLimit", c.c_int64),
        ("LimitFlags", D),
        ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t),
        ("ActiveProcessLimit", D),
        ("Affinity", c.c_size_t),
        ("PriorityClass", D),
        ("SchedulingClass", D),
    ]


class JobExtendedLimitInfo(c.Structure):
    """Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION layout (144 bytes; LimitFlags @ 16)."""

    _fields_ = [
        ("BasicLimitInformation", JobBasicLimitInfo),
        ("IoInfo", IoCounters),
        ("ProcessMemoryLimit", c.c_size_t),
        ("JobMemoryLimit", c.c_size_t),
        ("PeakProcessMemoryUsed", c.c_size_t),
        ("PeakJobMemoryUsed", c.c_size_t),
    ]


def _is_windows():
    return os.name == "nt"


def is_disabled(env=None):
    """Check for an explicit WINBOX_DISABLE opt-out from candidate isolation."""
    src = os.environ if env is None else env
    return (src.get(DISABLE_ENV) or "").strip().lower() in {"1", "true", "yes", "on"}


def is_enabled(env=None):
    """Enforce isolation on Windows unless explicitly disabled."""
    return _is_windows() and not is_disabled(env)


def _win_error(code=None):
    err = c.get_last_error() if code is None and hasattr(c, "get_last_error") else (code or 0)
    if hasattr(c, "WinError"):
        return c.WinError(err)
    return OSError(err, f"Win32 error {err}")


def check(ok):
    if not ok:
        raise _win_error()


def random_sid():
    return "S-1-5-21-" + "-".join(str(int.from_bytes(os.urandom(4), "little")) for _ in range(3)) + "-1001"


def scope_sid():
    """Return a stable per-run Windows scope SID shared across parent and child processes."""
    global _SCOPE_CACHE
    env_sid = os.environ.get("GRADER_WINBOX_SCOPE", "").strip()
    if env_sid:
        _SCOPE_CACHE = env_sid
        return env_sid
    if _SCOPE_CACHE:
        os.environ["GRADER_WINBOX_SCOPE"] = _SCOPE_CACHE
        return _SCOPE_CACHE
    _SCOPE_CACHE = random_sid()
    os.environ["GRADER_WINBOX_SCOPE"] = _SCOPE_CACHE
    return _SCOPE_CACHE


def _bind_kernel32():
    if not _is_windows() or c.sizeof(P) != 8:
        raise RuntimeError("Windows x64 isolation required")
    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.argtypes = [P, W]
    k.CreateJobObjectW.restype = P
    k.SetInformationJobObject.argtypes = [P, c.c_int, P, D]
    k.SetInformationJobObject.restype = c.c_int
    k.QueryInformationJobObject.argtypes = [P, c.c_int, P, D, P]
    k.QueryInformationJobObject.restype = c.c_int
    k.TerminateJobObject.argtypes = [P, D]
    k.TerminateJobObject.restype = c.c_int
    k.AssignProcessToJobObject.argtypes = [P, P]
    k.AssignProcessToJobObject.restype = c.c_int
    k.CloseHandle.argtypes = [P]
    k.CloseHandle.restype = c.c_int
    k.LocalFree.argtypes = [P]
    k.LocalFree.restype = P
    k.WaitForSingleObject.argtypes = [P, D]
    k.WaitForSingleObject.restype = D
    k.GetExitCodeProcess.argtypes = [P, P]
    k.GetExitCodeProcess.restype = c.c_int
    k.GetStdHandle.argtypes = [D]
    k.GetStdHandle.restype = P
    k.GetCurrentThreadId.argtypes = []
    k.GetCurrentThreadId.restype = D
    k.GetHandleInformation.argtypes = [P, P]
    k.GetHandleInformation.restype = c.c_int
    k.SetHandleInformation.argtypes = [P, D, D]
    k.SetHandleInformation.restype = c.c_int
    k.InitializeProcThreadAttributeList.argtypes = [P, D, D, P]
    k.InitializeProcThreadAttributeList.restype = c.c_int
    k.UpdateProcThreadAttribute.argtypes = [P, D, c.c_size_t, P, c.c_size_t, P, P]
    k.UpdateProcThreadAttribute.restype = c.c_int
    k.DeleteProcThreadAttributeList.argtypes = [P]
    k.DeleteProcThreadAttributeList.restype = None
    return k


def _bind_advapi32():
    if not _is_windows() or c.sizeof(P) != 8:
        raise RuntimeError("Windows x64 isolation required")
    a = c.WinDLL("advapi32", use_last_error=True)
    a.OpenProcessToken.argtypes = [P, D, P]
    a.OpenProcessToken.restype = c.c_int
    a.GetTokenInformation.argtypes = [P, c.c_int, P, D, P]
    a.GetTokenInformation.restype = c.c_int
    a.SetTokenInformation.argtypes = [P, c.c_int, P, D]
    a.SetTokenInformation.restype = c.c_int
    a.CreateRestrictedToken.argtypes = [P, D, D, P, D, P, D, P, P]
    a.CreateRestrictedToken.restype = c.c_int
    a.IsTokenRestricted.argtypes = [P]
    a.IsTokenRestricted.restype = c.c_int
    a.ConvertStringSidToSidW.argtypes = [W, P]
    a.ConvertStringSidToSidW.restype = c.c_int
    a.GetLengthSid.argtypes = [P]
    a.GetLengthSid.restype = D
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [W, D, P, P]
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = c.c_int
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [P, D, D, P, P]
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = c.c_int
    a.GetSecurityDescriptorDacl.argtypes = [P, P, P, P]
    a.GetSecurityDescriptorDacl.restype = c.c_int
    a.GetSecurityInfo.argtypes = [P, D, D, P, P, P, P, P]
    a.GetSecurityInfo.restype = D
    a.SetSecurityInfo.argtypes = [P, D, D, P, P, P, P]
    a.SetSecurityInfo.restype = D
    a.SetNamedSecurityInfoW.argtypes = [W, D, D, P, P, P, P]
    a.SetNamedSecurityInfoW.restype = D
    a.CreateProcessAsUserW.argtypes = [P, W, P, P, P, c.c_int, D, P, W, P, P]
    a.CreateProcessAsUserW.restype = c.c_int
    return a


def _bind_user32():
    if not _is_windows() or c.sizeof(P) != 8:
        raise RuntimeError("Windows x64 isolation required")
    u = c.WinDLL("user32", use_last_error=True)
    u.GetProcessWindowStation.argtypes = []
    u.GetProcessWindowStation.restype = P
    u.GetThreadDesktop.argtypes = [D]
    u.GetThreadDesktop.restype = P
    return u


def _bind_shell32():
    if not _is_windows() or c.sizeof(P) != 8:
        raise RuntimeError("Windows x64 isolation required")
    s = c.WinDLL("shell32", use_last_error=True)
    s.IsUserAnAdmin.argtypes = []
    s.IsUserAnAdmin.restype = c.c_int
    return s


def account():
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    owner = subprocess.check_output(
        [str(system32 / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
        timeout=10,
    ).decode(errors="ignore").split(",")[-1].strip().strip('"')
    return owner


def build_sddl(rights=(), is_dir=True):
    """Build file-safe SDDL: denies Restricted Code on private paths; grants scope + S-1-5-113 on writable paths."""
    entries = [("S-1-5-32-544", "F"), ("S-1-5-18", "F"), *rights]
    if rights:
        entries.append(("S-1-5-113", rights[0][1]))
    inh = "OICI" if is_dir else ""
    prefix = "D:P" if rights else f"D:P(D;{inh};FA;;;RC)"
    return prefix + "".join(f"(A;{inh};{ACL_MASKS[r]};;;{s})" for s, r in entries)


def private_acl(path, rights=(), low=False):
    """Apply protected NTFS DACL (and optional Low IL) on a directory or file."""
    k = _bind_kernel32()
    a = _bind_advapi32()
    shell32 = _bind_shell32()
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    owner = account()
    p = Path(path)
    if not owner.startswith("S-1-") or len(p.parts) < 2:
        raise RuntimeError("Private root cannot be established")
    if not shell32.IsUserAnAdmin() and owner != "S-1-5-18":
        raise RuntimeError("Dedicated elevated verifier required (set WINBOX_DISABLE=1 for non-elevated local dev)")
    is_dir = p.is_dir()
    sddl = build_sddl(rights=rights, is_dir=is_dir)
    desc, dacl, present, default = P(), P(), D(), D()
    check(a.ConvertStringSecurityDescriptorToSecurityDescriptorW(W(sddl), D(1), ref(desc), None))
    try:
        check(a.GetSecurityDescriptorDacl(desc, ref(present), ref(dacl), ref(default)))
        if not present.value or not dacl:
            raise RuntimeError("No private DACL")
        rc = a.SetNamedSecurityInfoW(W(str(p)), D(1), D(0x80000004), None, None, dacl, None)
        if rc:
            raise _win_error(rc)
    finally:
        k.LocalFree(desc)
    if low:
        subprocess.run(
            [str(system32 / "icacls.exe"), str(p), "/setintegritylevel", "(OI)(CI)L" if is_dir else "L", "/Q", "/L"],
            timeout=90,
            check=True,
            stdout=subprocess.DEVNULL,
        )


def make_readonly(root):
    """Mark plugin source files read-only while leaving Binaries/ and Intermediate/ writable for UBT."""
    root = Path(root)
    if not root.exists():
        return 0
    count = 0
    for p in sorted(root.rglob("*")):
        try:
            if any(part in READONLY_SKIP_DIRS for part in p.relative_to(root).parts):
                continue
            if p.is_file():
                mode = p.stat().st_mode
                os.chmod(p, mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)
                count += 1
        except OSError:
            pass
    return count


def packaged_game_root(exe):
    """Resolve the packaged game root so Low-IL processes can read sibling Windows/Engine/ data.

    Packaged UE5 executables live at <Windows>/<Game>/Binaries/Win64/<Game>.exe while shared
    engine content lives at <Windows>/Engine/. Granting only <Windows>/<Game> causes Low-IL
    processes to fail reading Windows/Engine/ (e.g. Nanite::FTessellationTable).
    """
    exe_p = Path(exe).resolve()
    if len(exe_p.parents) >= 4 and (exe_p.parents[3] / "Engine").is_dir():
        return exe_p.parents[3]
    if (exe_p.parent / "Engine").is_dir():
        return exe_p.parent
    if (
        len(exe_p.parents) >= 3
        and exe_p.parent.name.lower() == "win64"
        and exe_p.parents[1].name.lower() == "binaries"
    ):
        return exe_p.parents[2]
    return exe_p.parent


def _saved_dir_for_exe(exe):
    exe_p = Path(exe).resolve()
    if len(exe_p.parents) >= 4 and (exe_p.parents[3] / "Engine").is_dir():
        return exe_p.parents[2] / "Saved"
    return packaged_game_root(exe_p) / "Saved"


def job():
    k = _bind_kernel32()
    h = k.CreateJobObjectW(None, None)
    check(h)
    limits = JobExtendedLimitInfo()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    check(k.SetInformationJobObject(P(h), 9, ref(limits), c.sizeof(limits)))
    return P(h)


def _sid(a, text):
    value = P()
    check(a.ConvertStringSidToSidW(W(text), ref(value)))
    return value


_SCOPE_SID_RE = re.compile(r"^S-1-5-21-(?:[0-9]+-){3}1001$")


def _grant_window_access(scope):
    """Grant the per-run scope SID non-ACL WindowStation and Desktop access when hosted under SYSTEM."""
    if not _SCOPE_SID_RE.fullmatch(scope):
        raise ValueError(f"invalid scope SID: {scope!r}")
    k = _bind_kernel32()
    a = _bind_advapi32()
    u = _bind_user32()
    hwinsta = u.GetProcessWindowStation()
    hdesk = u.GetThreadDesktop(k.GetCurrentThreadId())
    targets = [(hwinsta, "0x0002037F"), (hdesk, "0x000201FF")]
    for handle, mask in targets:
        if not handle:
            continue
        old_dacl, sd, sddl_ptr, new_sd, new_dacl = P(), P(), P(), P(), P()
        present, default = D(), D()
        try:
            rc = a.GetSecurityInfo(P(handle), D(7), D(4), None, None, ref(old_dacl), None, ref(sd))
            if rc:
                raise _win_error(rc)
            check(a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, D(1), D(4), ref(sddl_ptr), None))
            sddl = c.wstring_at(sddl_ptr)
            if f";;;{scope})" in sddl:
                continue
            updated = (sddl if sddl else "D:") + f"(A;;{mask};;;{scope})"
            check(a.ConvertStringSecurityDescriptorToSecurityDescriptorW(W(updated), D(1), ref(new_sd), None))
            check(a.GetSecurityDescriptorDacl(new_sd, ref(present), ref(new_dacl), ref(default)))
            if not present.value or not new_dacl:
                raise RuntimeError("No window station/desktop DACL")
            rc = a.SetSecurityInfo(P(handle), D(7), D(4), None, None, new_dacl, None)
            if rc:
                raise _win_error(rc)
        finally:
            if new_sd:
                k.LocalFree(new_sd)
            if sddl_ptr:
                k.LocalFree(sddl_ptr)
            if sd:
                k.LocalFree(sd)


def restricted_token(scope):
    """Create a low-integrity restricted primary token with Administrators deny-only."""
    k = _bind_kernel32()
    a = _bind_advapi32()
    scope_list = [scope] if isinstance(scope, str) else list(scope)
    source, result = P(), P()
    check(a.OpenProcessToken(P(-1), D(0x008B), ref(source)))
    owner = account()
    is_system = owner == "S-1-5-18"
    base_names = ["S-1-1-0", "S-1-5-11", "S-1-5-32-545", "S-1-5-4", "S-1-5-12", *scope_list]
    # Under SYSTEM (S-1-5-18), omit S-1-5-18 from SidsToRestrict so the restricted child
    # cannot inherit SYSTEM Full Control on private or read-only verifier paths.
    names = base_names if is_system else [owner, *base_names]
    ids = [_sid(a, x) for x in names + ["S-1-5-32-544", "S-1-16-4096"]]
    try:
        deny = SidAndAttributes(ids[-2], 0)
        logon = c.create_string_buffer(512)
        n = D()
        logon_sid = None
        if a.GetTokenInformation(source, 28, logon, D(512), ref(n)):
            logon_sid = SidAndAttributes.from_buffer(logon, c.sizeof(P)).Sid
        else:
            err = c.get_last_error() if hasattr(c, "get_last_error") else 0
            if not (is_system and err == 1168):
                raise _win_error(err)
        restrict_entries = [SidAndAttributes(i, 0) for i in ids[:-2]]
        if logon_sid:
            restrict_entries.append(SidAndAttributes(logon_sid, 0))
        restrict = (SidAndAttributes * len(restrict_entries))(*restrict_entries)
        check(a.CreateRestrictedToken(
            source, D(1), D(1), ref(deny), D(0), None, D(len(restrict)), restrict, ref(result),
        ))
        desc, dacl, present, default = P(), P(), D(), D()
        sddl = (
            f"D:(A;;GA;;;SY)(A;;GA;;;{scope_list[0]})"
            if is_system
            else f"D:(A;;GA;;;SY)(A;;GA;;;{owner})(A;;GA;;;{scope_list[0]})"
        )
        check(a.ConvertStringSecurityDescriptorToSecurityDescriptorW(W(sddl), D(1), ref(desc), None))
        try:
            check(a.GetSecurityDescriptorDacl(desc, ref(present), ref(dacl), ref(default)))
            check(a.SetTokenInformation(result, 6, ref(dacl), D(c.sizeof(P))))
        finally:
            k.LocalFree(desc)
        low = SidAndAttributes(ids[-1], 0x20)
        sid_len = a.GetLengthSid(ids[-1])
        check(a.SetTokenInformation(result, 25, ref(low), D(c.sizeof(low) + sid_len)))
        if not a.IsTokenRestricted(result):
            raise RuntimeError("Unrestricted token refused")
        if is_system:
            _grant_window_access(scope_list[0])
        return result
    finally:
        k.CloseHandle(source)
        for ptr in ids:
            k.LocalFree(ptr)


def _is_blocked_env(name):
    up = name.upper()
    return any(up.startswith(p) for p in BLOCKED_ENV_PREFIXES) or any(s in up for s in BLOCKED_ENV_SUBSTRINGS)


def sanitize_env(base_env=None, extra_env=None, temp_dir=None, home_dir=None, project_dir=None):
    """Build a sanitized Windows environment for isolated candidate child processes."""
    src = os.environ if base_env is None else base_env
    upper_map = {k.upper(): (k, v) for k, v in src.items()}
    env = {}
    for key in SAFE_WIN_ENV:
        if key in upper_map:
            orig_k, val = upper_map[key]
            env[orig_k] = val
    base_home = None
    if home_dir is not None:
        base_home = Path(home_dir).resolve()
    elif project_dir is not None:
        base_home = Path(project_dir).resolve() / ".winbox_home"
    elif temp_dir is not None:
        base_home = Path(temp_dir).resolve().parent
    if base_home is not None:
        local_app = base_home / "AppData" / "Local"
        roam_app = base_home / "AppData" / "Roaming"
        zen = base_home / "Zen"
        uba = base_home / "UBA"
        for d in (base_home, local_app, roam_app, zen, uba):
            d.mkdir(parents=True, exist_ok=True)
        env["USERPROFILE"] = str(base_home)
        env["LOCALAPPDATA"] = str(local_app)
        env["APPDATA"] = str(roam_app)
        env["UE-ZenDataPath"] = str(zen)
        env["UBA_ROOT"] = str(uba)
    effective_temp = Path(temp_dir).resolve() if temp_dir is not None else (base_home / "tmp" if base_home else None)
    if effective_temp is not None:
        effective_temp.mkdir(parents=True, exist_ok=True)
        env["TEMP"] = str(effective_temp)
        env["TMP"] = str(effective_temp)
    for k, v in (extra_env or {}).items():
        if _is_blocked_env(str(k)):
            continue
        env[str(k)] = str(v)
    env.pop("PYTHONPATH", None)
    return env


def _build_cmdline(argv):
    args = [str(x) for x in argv]
    if args and args[0].lower().endswith((".bat", ".cmd")):
        comspec = os.environ.get("COMSPEC") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
        inner = subprocess.list2cmdline(args)
        return f'"{comspec}" /d /c "{inner}"'
    return subprocess.list2cmdline(args)


def _valid_std_handle(k, which):
    invalid = (1 << (c.sizeof(P) * 8)) - 1
    h = k.GetStdHandle(D(which & 0xFFFFFFFF))
    if not h or h == invalid:
        return None
    flags = D()
    if not k.GetHandleInformation(P(h), ref(flags)):
        return None
    if not (flags.value & HANDLE_FLAG_INHERIT):
        if not k.SetHandleInformation(P(h), D(HANDLE_FLAG_INHERIT), D(HANDLE_FLAG_INHERIT)):
            return None
    return h


def protected_paths(grader_root=None, logs_root=None):
    """Canonical private paths that candidate processes must be denied access to."""
    here = Path(__file__).resolve().parent
    g_root = Path(grader_root).resolve() if grader_root else here
    default_logs = os.environ.get("VERIFIER_LOGS") or (r"C:\logs\verifier" if _is_windows() else "/logs/verifier")
    l_root = Path(logs_root).resolve() if logs_root else Path(default_logs).resolve()
    out = [g_root, l_root]
    raw = os.environ.get("GRADER_WINBOX_DENY", "").strip()
    if raw:
        for item in raw.split(os.pathsep):
            if item.strip():
                p = Path(item.strip()).resolve()
                if p not in out:
                    out.append(p)
    return out


def _is_under_protected(path, protected):
    try:
        rp = Path(path).resolve()
    except OSError:
        return True
    for prot in protected:
        try:
            pr = Path(prot).resolve()
            if rp == pr or pr in rp.parents:
                return True
        except OSError:
            continue
    return False


def extract_writable_from_cmd(cmd, protected=()):
    """Extract legitimate output directories named on a candidate command line, excluding protected paths."""
    found = []
    args = [str(a) for a in cmd]
    i = 0
    while i < len(args):
        arg = args[i]
        low = arg.lower()
        if low == "--out" and i + 1 < len(args):
            found.append(Path(args[i + 1]))
            i += 2
            continue
        matched = False
        for pref in DIR_OUTPUT_FLAGS:
            if low.startswith(pref):
                val = arg[len(pref):].strip('"')
                if val:
                    found.append(Path(val))
                matched = True
                break
        if not matched:
            for pref in FILE_OUTPUT_FLAGS:
                if low.startswith(pref):
                    val = arg[len(pref):].strip('"')
                    if val:
                        p = Path(val)
                        found.append(p.parent if p.suffix else p)
                    break
        i += 1
    out = []
    seen = set()
    for p in found:
        if _is_under_protected(p, protected):
            continue
        key = str(p.resolve())
        if key not in seen:
            seen.add(key)
            out.append(p.resolve())
    return out


def prepare_candidate_dir(path, scope=None, protected=None):
    """Apply scope + Low-IL ACL on a candidate directory outside protected paths."""
    if not is_enabled():
        return Path(path).resolve()
    p = Path(path).resolve()
    prot = protected_paths() if protected is None else list(protected)
    if _is_under_protected(p, prot):
        return p
    sc = scope or scope_sid()
    p.mkdir(parents=True, exist_ok=True)
    private_acl(p, [(sc, "M")], low=True)
    return p


def prepare_packaged_root(exe, scope=None, protected=None):
    """Prepare packaged game root (including sibling Windows/Engine/) for Low-IL execution."""
    pkg_root = packaged_game_root(exe)
    saved_dir = _saved_dir_for_exe(exe)
    saved_dir.mkdir(parents=True, exist_ok=True)
    prepare_candidate_dir(pkg_root, scope=scope, protected=protected)
    return pkg_root


def run_isolated(argv, cwd, env, scope, timeout_s=None):
    """Execute argv under a Windows x64 low-integrity restricted token and kill-on-close Job Object."""
    k = _bind_kernel32()
    a = _bind_advapi32()
    token = restricted_token(scope)
    h_job = job()
    h_in = _valid_std_handle(k, -10)
    h_out = _valid_std_handle(k, -11)
    h_err = _valid_std_handle(k, -12)
    uniq_std = list(dict.fromkeys(h for h in (h_in, h_out, h_err) if h))
    attr_count = 2 if uniq_std else 1
    size = c.c_size_t()
    k.InitializeProcThreadAttributeList(None, D(attr_count), D(0), ref(size))
    buf = c.create_string_buffer(size.value)
    check(k.InitializeProcThreadAttributeList(buf, D(attr_count), D(0), ref(size)))
    si, pi = StartupInfoExW(), ProcessInfo()
    si.cb = c.sizeof(si)
    si.lpAttributeList = c.addressof(buf)
    handle_arr = None
    inherit = 0
    try:
        check(k.UpdateProcThreadAttribute(buf, D(0), PROC_THREAD_ATTRIBUTE_JOB_LIST, ref(h_job), c.sizeof(h_job), None, None))
        if uniq_std:
            si.dwFlags |= STARTF_USESTDHANDLES
            si.hStdInput = P(h_in) if h_in else None
            si.hStdOutput = P(h_out) if h_out else None
            si.hStdError = P(h_err) if h_err else None
            handle_arr = (P * len(uniq_std))(*(P(h) for h in uniq_std))
            check(k.UpdateProcThreadAttribute(
                buf, D(0), PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handle_arr, c.sizeof(handle_arr), None, None,
            ))
            inherit = 1
        block = c.create_unicode_buffer("".join(f"{ek}={env[ek]}\0" for ek in sorted(env)) + "\0")
        cmdline = c.create_unicode_buffer(_build_cmdline(argv))
        flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT
        check(a.CreateProcessAsUserW(
            token, None, cmdline, None, None, inherit, D(flags), block, W(str(cwd)), ref(si), ref(pi),
        ))
    except BaseException:
        k.CloseHandle(h_job)
        raise
    finally:
        k.CloseHandle(token)
        k.DeleteProcThreadAttributeList(buf)

    k.CloseHandle(P(pi.hThread))
    try:
        wait_ms = D(max(1, int(timeout_s * 1000))) if timeout_s is not None else D(0xFFFFFFFF)
        rc = k.WaitForSingleObject(P(pi.hProcess), wait_ms)
        if rc == WAIT_TIMEOUT:
            k.TerminateJobObject(h_job, D(EXIT_TIMEOUT))
            return EXIT_TIMEOUT
        check(rc == 0)
        code = D()
        check(k.GetExitCodeProcess(P(pi.hProcess), ref(code)))
        k.TerminateJobObject(h_job, D(1))
        deadline = time.monotonic() + 10.0
        stats = (D * 12)()
        while True:
            if not k.QueryInformationJobObject(h_job, 1, ref(stats), D(c.sizeof(stats)), None):
                break
            if stats[10] == 0 or time.monotonic() >= deadline:
                break
            time.sleep(0.025)
        return int(code.value)
    finally:
        k.CloseHandle(P(pi.hProcess))
        k.CloseHandle(h_job)


def prefix_for_windows(cwd=None, env=(), project=None, writable=(), timeout=None, reacl_project=True):
    """Return command prefix invoking this module as the Windows x64 restricted-token launcher."""
    sc = scope_sid()
    proj = project or os.environ.get("GRADER_WINBOX_CAND")
    parts = [sys.executable, "-I", "-X", "utf8", os.path.abspath(__file__), "run", "--scope", sc]
    if proj:
        parts += ["--project", str(Path(proj).resolve())]
    if cwd:
        parts += ["--cwd", str(Path(cwd).resolve())]
    if not reacl_project:
        parts += ["--no-reacl-project"]
    if timeout is not None:
        parts += ["--timeout", str(int(max(1, timeout)))]
    for w in writable or ():
        parts += ["--writable", str(Path(w).resolve())]
    for item in env:
        if isinstance(item, tuple) and len(item) == 2:
            k, v = item
            if not _is_blocked_env(str(k)):
                parts += ["--env", f"{k}={v}"]
        elif os.environ.get(item) is not None and not _is_blocked_env(str(item)):
            parts += ["--env", f"{item}={os.environ[item]}"]
    parts.append("--")
    return parts


def wrap_windows_cmd(cmd, timeout_s=None, project=None, writable=None, extra_env=None, cwd=None, reacl_project=True):
    """Wrap a candidate command for isolated execution on Windows (or pass through when disabled)."""
    raw = [str(x) for x in cmd]
    if not is_enabled():
        return raw
    env_pairs = list((extra_env or {}).items())
    prefix = prefix_for_windows(
        cwd=cwd,
        env=env_pairs,
        project=project,
        writable=writable or (),
        timeout=timeout_s,
        reacl_project=reacl_project,
    )
    return prefix + raw


def preflight_acl_check(deny_probes, cand_dir=None, scope=None, runner=subprocess.run):
    """Verify via the restricted token that deny_probes are unreadable/unwritable while cand_dir is writable."""
    sc = scope or scope_sid()
    probes = [str(Path(p).resolve()) for p in deny_probes if Path(p).exists()]
    if is_disabled():
        return {"ok": True, "mode": "disabled", "scope": sc, "checked": []}
    if not _is_windows():
        checked = [{"path": p, "denied": True, "detail": "non-windows-dry-run"} for p in probes]
        return {"ok": True, "mode": "non-windows", "scope": sc, "checked": checked}
    cleanup_dir = None
    if cand_dir:
        proj = Path(cand_dir).resolve()
        proj.mkdir(parents=True, exist_ok=True)
    elif os.environ.get("GRADER_WINBOX_CAND"):
        proj = Path(os.environ["GRADER_WINBOX_CAND"]).resolve()
        proj.mkdir(parents=True, exist_ok=True)
    else:
        cleanup_dir = Path(tempfile.mkdtemp(prefix="winbox_pf_")).resolve()
        proj = cleanup_dir
        private_acl(proj, [(sc, "M")], low=True)
    probe_code = (
        "import json, os, sys\n"
        "probes = json.loads(sys.argv[1])\n"
        "cand_dir = sys.argv[2]\n"
        "bad = []\n"
        "for p in probes:\n"
        "  if os.path.isfile(p):\n"
        "    try:\n"
        "      with open(p, 'rb') as f: f.read(1)\n"
        "      bad.append('read:' + p)\n"
        "    except OSError: pass\n"
        "  elif os.path.isdir(p):\n"
        "    t = os.path.join(p, '.winbox_acl_probe')\n"
        "    try:\n"
        "      with open(t, 'wb') as f: f.write(b'x')\n"
        "      os.unlink(t)\n"
        "      bad.append('write:' + p)\n"
        "    except OSError: pass\n"
        "    try:\n"
        "      os.listdir(p)\n"
        "      bad.append('list:' + p)\n"
        "    except OSError: pass\n"
        "ok_f = os.path.join(cand_dir, '.winbox_ok_probe')\n"
        "try:\n"
        "  with open(ok_f, 'w') as f: f.write('ok')\n"
        "  os.unlink(ok_f)\n"
        "except OSError as e:\n"
        "  bad.append('cand_write_denied:' + str(e))\n"
        "if bad:\n"
        "  sys.stderr.write('ACL_BREACH:' + ','.join(bad) + '\\n')\n"
        "  sys.exit(42)\n"
        "sys.exit(0)\n"
    )
    try:
        cmd = prefix_for_windows(cwd=proj, project=proj, writable=[proj], timeout=20, reacl_project=False) + [
            sys.executable, "-I", "-c", probe_code, json.dumps(probes), str(proj),
        ]
        r = runner(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode == 42 or "ACL_BREACH:" in (r.stderr or ""):
            raise RuntimeError(f"winbox preflight ACL denial failed: {(r.stderr or '').strip()}")
        if r.returncode != 0:
            raise RuntimeError(f"winbox preflight probe failed (exit {r.returncode}): {(r.stderr or '').strip()}")
        checked = [{"path": p, "denied": True, "detail": "restricted-token-verified"} for p in probes]
        return {"ok": True, "mode": "restricted_token_low_il", "scope": sc, "checked": checked}
    finally:
        if cleanup_dir is not None:
            shutil.rmtree(cleanup_dir, ignore_errors=True)


def preflight_isolation(grader_root=None, logs_root=None, cand_dir=None, runner=subprocess.run):
    """Fail-closed Windows isolation setup and negative-control preflight probe."""
    if is_disabled():
        return {"ok": True, "mode": "disabled"}
    if not _is_windows():
        return {"ok": True, "mode": "non-windows"}
    _bind_kernel32()
    _bind_advapi32()
    sc = scope_sid()
    paths = protected_paths(grader_root=grader_root, logs_root=logs_root)
    g_root, l_root = paths[0], paths[1]
    l_root.mkdir(parents=True, exist_ok=True)
    os.environ["GRADER_WINBOX_DENY"] = os.pathsep.join(str(p) for p in paths)
    for p in paths:
        if p.exists():
            private_acl(p)
    probe_file = g_root / "grade.py"
    if not probe_file.is_file():
        probe_file = Path(__file__).resolve()
    deny_probes = [g_root, probe_file, l_root]
    cleanup_dir = None
    if cand_dir is not None:
        target_cand = Path(cand_dir).resolve()
        target_cand.mkdir(parents=True, exist_ok=True)
        os.environ["GRADER_WINBOX_CAND"] = str(target_cand)
        private_acl(target_cand, [(sc, "M")], low=True)
    else:
        cleanup_dir = Path(tempfile.mkdtemp(prefix="winbox_preflight_")).resolve()
        target_cand = cleanup_dir
        private_acl(target_cand, [(sc, "M")], low=True)
    try:
        pf = preflight_acl_check(deny_probes, cand_dir=target_cand, scope=sc, runner=runner)
        return {
            "ok": True,
            "mode": "restricted_token_low_il",
            "scope": sc,
            "protected": [str(p) for p in paths],
            "preflight": pf,
        }
    finally:
        if cleanup_dir is not None:
            shutil.rmtree(cleanup_dir, ignore_errors=True)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "run":
        args = args[1:]
    if "--" in args:
        cut = args.index("--")
        opts, cmd = args[:cut], args[cut + 1:]
    else:
        opts, cmd = args, []
    ap = argparse.ArgumentParser()
    ap.add_argument("--exec", action="store_true", dest="do_exec")
    ap.add_argument("--cwd", default=None)
    ap.add_argument("--scope", default=None)
    ap.add_argument("--project", default=None)
    ap.add_argument("--no-reacl-project", action="store_true", dest="no_reacl_project")
    ap.add_argument("--writable", action="append", default=[])
    ap.add_argument("--timeout", type=float, default=None)
    ap.add_argument("--env", action="append", default=[])
    parsed = ap.parse_args(opts)
    if not cmd:
        sys.stderr.write("usage: winbox.py run [--cwd DIR] [--scope SID] [--project DIR] [--writable DIR] [--timeout S] [--env K=V ...] -- CMD [ARGS...]\n")
        return EXIT_SETUP_FAIL
    if not _is_windows():
        sys.stderr.write("winbox: run is only supported on Windows\n")
        return EXIT_SETUP_FAIL
    try:
        sc = parsed.scope or scope_sid()
        deny = protected_paths()
        proj = Path(parsed.project).resolve() if parsed.project else (
            Path(os.environ["GRADER_WINBOX_CAND"]).resolve() if os.environ.get("GRADER_WINBOX_CAND") else (
                Path(parsed.cwd).resolve() if parsed.cwd else Path.cwd()
            )
        )
        grant_dirs = []
        if not parsed.no_reacl_project:
            grant_dirs.append(proj)
        for w in parsed.writable:
            grant_dirs.append(Path(w).resolve())
        grant_dirs.extend(extract_writable_from_cmd(cmd, protected=deny))
        seen = set()
        for gd in grant_dirs:
            if _is_under_protected(gd, deny):
                continue
            key = str(gd)
            if key in seen:
                continue
            seen.add(key)
            gd.mkdir(parents=True, exist_ok=True)
            private_acl(gd, [(sc, "M")], low=True)
        base_dir = grant_dirs[0] if (parsed.no_reacl_project and grant_dirs) else proj
        home_dir = base_dir / ".winbox_home"
        temp_dir = home_dir / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        if str(base_dir) not in seen and not _is_under_protected(home_dir, deny):
            private_acl(home_dir, [(sc, "M")], low=True)
        extra = {}
        for pair in parsed.env:
            if "=" in pair:
                ek, ev = pair.split("=", 1)
                extra[ek] = ev
        env = sanitize_env(os.environ, extra_env=extra, temp_dir=temp_dir, home_dir=home_dir)
        cwd = str(Path(parsed.cwd).resolve()) if parsed.cwd else str(proj)
        return run_isolated(cmd, cwd=cwd, env=env, scope=sc, timeout_s=parsed.timeout)
    except Exception as exc:
        sys.stderr.write(f"winbox setup failure: {exc}\n")
        return EXIT_SETUP_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
