"""Cross-platform unit tests for Windows x64 candidate process isolation (winbox.py)."""
import ctypes as c
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

GRADER = Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"
if str(GRADER) not in sys.path:
    sys.path.insert(0, str(GRADER))

import winbox  # noqa: E402


class _FakeFn:
    def __init__(self, side_effect=None, return_value=1):
        self.argtypes = None
        self.restype = None
        self.calls = []
        self._side_effect = side_effect
        self._return_value = return_value

    def __call__(self, *args):
        self.calls.append(args)
        if self._side_effect is not None:
            return self._side_effect(*args)
        return self._return_value


class _FakeDLL:
    def __init__(self, names, overrides=None):
        self._names = list(names)
        overrides = overrides or {}
        for name in names:
            val = overrides.get(name)
            if isinstance(val, _FakeFn):
                setattr(self, name, val)
            elif callable(val):
                setattr(self, name, _FakeFn(side_effect=val))
            else:
                setattr(self, name, _FakeFn(return_value=1 if val is None else val))


class StructLayoutAndBindings(unittest.TestCase):
    @unittest.skipUnless(c.sizeof(c.c_void_p) == 8, "64-bit layout test")
    def test_x64_structure_sizes_and_offsets(self):
        self.assertEqual(c.sizeof(winbox.StartupInfoExW), 112)
        self.assertEqual(winbox.StartupInfoExW.cb.offset, 0)
        self.assertEqual(winbox.StartupInfoExW.dwFlags.offset, 60)
        self.assertEqual(winbox.StartupInfoExW.hStdInput.offset, 80)
        self.assertEqual(winbox.StartupInfoExW.hStdOutput.offset, 88)
        self.assertEqual(winbox.StartupInfoExW.hStdError.offset, 96)
        self.assertEqual(winbox.StartupInfoExW.lpAttributeList.offset, 104)

        self.assertEqual(c.sizeof(winbox.ProcessInfo), 24)
        self.assertEqual(winbox.ProcessInfo.hProcess.offset, 0)
        self.assertEqual(winbox.ProcessInfo.hThread.offset, 8)
        self.assertEqual(winbox.ProcessInfo.dwProcessId.offset, 16)
        self.assertEqual(winbox.ProcessInfo.dwThreadId.offset, 20)

        self.assertEqual(c.sizeof(winbox.SidAndAttributes), 16)
        self.assertEqual(c.sizeof(winbox.JobExtendedLimitInfo), 144)
        self.assertEqual(winbox.JobBasicLimitInfo.LimitFlags.offset, 16)

    def test_bind_functions_set_explicit_argtypes_and_restypes(self):
        k_names = [
            "CreateJobObjectW", "SetInformationJobObject", "QueryInformationJobObject",
            "TerminateJobObject", "AssignProcessToJobObject", "CloseHandle", "LocalFree",
            "WaitForSingleObject", "GetExitCodeProcess", "GetStdHandle", "GetCurrentThreadId",
            "GetHandleInformation", "SetHandleInformation",
            "InitializeProcThreadAttributeList", "UpdateProcThreadAttribute",
            "DeleteProcThreadAttributeList",
        ]
        a_names = [
            "OpenProcessToken", "GetTokenInformation", "SetTokenInformation",
            "CreateRestrictedToken", "IsTokenRestricted", "ConvertStringSidToSidW",
            "GetLengthSid", "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            "ConvertSecurityDescriptorToStringSecurityDescriptorW",
            "GetSecurityDescriptorDacl", "GetSecurityInfo", "SetSecurityInfo",
            "SetNamedSecurityInfoW", "CreateProcessAsUserW",
        ]
        s_names = ["IsUserAnAdmin"]
        u_names = ["GetProcessWindowStation", "GetThreadDesktop"]
        dlls = {
            "kernel32": _FakeDLL(k_names),
            "advapi32": _FakeDLL(a_names),
            "shell32": _FakeDLL(s_names),
            "user32": _FakeDLL(u_names),
        }

        def fake_windll(name, use_last_error=False):
            return dlls[name]

        with patch.object(winbox, "_is_windows", return_value=True), patch.object(winbox.c, "WinDLL", side_effect=fake_windll, create=True):
            k = winbox._bind_kernel32()
            a = winbox._bind_advapi32()
            s = winbox._bind_shell32()
            u = winbox._bind_user32()

        for name in k_names:
            fn = getattr(k, name)
            self.assertIsNotNone(fn.argtypes, f"kernel32.{name} missing argtypes")
            if name != "DeleteProcThreadAttributeList":
                self.assertIsNotNone(fn.restype, f"kernel32.{name} missing restype")
        self.assertIs(k.CreateJobObjectW.restype, c.c_void_p)
        self.assertIs(k.GetStdHandle.restype, c.c_void_p)
        self.assertIs(k.LocalFree.restype, c.c_void_p)

        for name in a_names:
            fn = getattr(a, name)
            self.assertIsNotNone(fn.argtypes, f"advapi32.{name} missing argtypes")
            self.assertIsNotNone(fn.restype, f"advapi32.{name} missing restype")
        self.assertEqual(len(a.CreateProcessAsUserW.argtypes), 11)
        self.assertEqual(len(a.CreateRestrictedToken.argtypes), 9)
        self.assertEqual(s.IsUserAnAdmin.argtypes, [])
        self.assertIs(s.IsUserAnAdmin.restype, c.c_int)
        for name in u_names:
            fn = getattr(u, name)
            self.assertIsNotNone(fn.argtypes, f"user32.{name} missing argtypes")
            self.assertIsNotNone(fn.restype, f"user32.{name} missing restype")

    def test_bind_rejects_non_windows(self):
        with patch.object(winbox, "_is_windows", return_value=False):
            with self.assertRaises(RuntimeError):
                winbox._bind_kernel32()
            with self.assertRaises(RuntimeError):
                winbox._bind_advapi32()


class SddlAndPathHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_build_sddl_file_safe_inheritance(self):
        dir_deny = winbox.build_sddl(rights=(), is_dir=True)
        self.assertTrue(dir_deny.startswith("D:P(D;OICI;FA;;;RC)"))
        self.assertIn("(A;OICI;FA;;;S-1-5-32-544)", dir_deny)
        self.assertIn("(A;OICI;FA;;;S-1-5-18)", dir_deny)

        file_deny = winbox.build_sddl(rights=(), is_dir=False)
        self.assertTrue(file_deny.startswith("D:P(D;;FA;;;RC)"))
        self.assertNotIn("OICI", file_deny)

        scope = "S-1-5-21-1-2-3-1001"
        dir_grant = winbox.build_sddl(rights=[(scope, "M")], is_dir=True)
        self.assertNotIn("(D;", dir_grant)
        self.assertIn(f"(A;OICI;0x1301bf;;;{scope})", dir_grant)
        self.assertIn("(A;OICI;0x1301bf;;;S-1-5-113)", dir_grant)

        file_grant = winbox.build_sddl(rights=[(scope, "RX")], is_dir=False)
        self.assertNotIn("OICI", file_grant)
        self.assertIn(f"(A;;0x1200a9;;;{scope})", file_grant)
        self.assertIn("(A;;0x1200a9;;;S-1-5-113)", file_grant)

    def test_make_readonly_skips_binaries_and_intermediate(self):
        plugin = self.tmp / "MyPlugin"
        src_file = plugin / "Source/MyPlugin/Mod.cpp"
        uplugin = plugin / "MyPlugin.uplugin"
        bin_file = plugin / "Binaries/Win64/MyPlugin.dll"
        inter_file = plugin / "Intermediate/Build/temp.obj"
        for p in (src_file, uplugin, bin_file, inter_file):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("data", encoding="utf-8")
            os.chmod(p, 0o644)

        count = winbox.make_readonly(plugin)
        self.assertEqual(count, 2)
        self.assertFalse(src_file.stat().st_mode & stat.S_IWUSR)
        self.assertFalse(uplugin.stat().st_mode & stat.S_IWUSR)
        self.assertTrue(bin_file.stat().st_mode & stat.S_IWUSR)
        self.assertTrue(inter_file.stat().st_mode & stat.S_IWUSR)
        # Restore write bits so cleanup succeeds cleanly on all platforms.
        for p in (src_file, uplugin):
            os.chmod(p, 0o644)

    def test_packaged_game_root_includes_sibling_engine(self):
        windows_dir = self.tmp / "Windows"
        (windows_dir / "Engine/Content").mkdir(parents=True)
        inner_exe = windows_dir / "UEGame/Binaries/Win64/UEGame.exe"
        inner_exe.parent.mkdir(parents=True)
        inner_exe.write_bytes(b"exe")

        self.assertEqual(winbox.packaged_game_root(inner_exe), windows_dir)
        with patch.object(winbox, "is_enabled", return_value=False):
            root = winbox.prepare_packaged_root(inner_exe)
        self.assertEqual(root, windows_dir)
        self.assertTrue((windows_dir / "UEGame/Saved").is_dir())

        # Without sibling Engine/, falls back to <Game> root.
        standalone = self.tmp / "Standalone/Binaries/Win64/UEGame.exe"
        standalone.parent.mkdir(parents=True)
        standalone.write_bytes(b"exe")
        self.assertEqual(winbox.packaged_game_root(standalone), self.tmp / "Standalone")

        # Flat test binary stays in its own parent directory.
        flat = self.tmp / "flat/game.exe"
        flat.parent.mkdir(parents=True)
        flat.write_bytes(b"exe")
        self.assertEqual(winbox.packaged_game_root(flat), flat.parent)

    def test_build_cmdline_wraps_bat_and_cmd_with_comspec(self):
        with patch.dict(os.environ, {"COMSPEC": r"C:\Windows\System32\cmd.exe"}):
            bat_cmd = winbox._build_cmdline([r"C:\UE\RunUAT.bat", "BuildCookRun", "-project=C:\\p\\UEGame.uproject"])
            self.assertTrue(bat_cmd.startswith('"C:\\Windows\\System32\\cmd.exe" /d /c "'))
            self.assertIn("RunUAT.bat", bat_cmd)

            cmd_script = winbox._build_cmdline([r"C:\tools\build.CMD", "--flag"])
            self.assertTrue(cmd_script.startswith('"C:\\Windows\\System32\\cmd.exe" /d /c "'))

            exe_cmd = winbox._build_cmdline([r"C:\Game\UEGame.exe", "-nullrhi"])
            self.assertFalse(exe_cmd.lower().startswith('"c:\\windows\\system32\\cmd.exe"'))
            self.assertIn("UEGame.exe", exe_cmd)

    def test_extract_writable_excludes_protected_paths(self):
        grader = self.tmp / "grader"
        logs = self.tmp / "verifier"
        work = self.tmp / "work"
        play_out = self.tmp / "play"
        for d in (grader, logs, work, play_out):
            d.mkdir()
        cmd = [
            "UEGame.exe",
            f"-abslog={play_out / 'game.log'}",
            f"-outputdir={work}",
            f"-status={logs / 'reward.json'}",
            "--out", str(grader / "leak"),
        ]
        writable = winbox.extract_writable_from_cmd(cmd, protected=[grader, logs])
        self.assertEqual(writable, [play_out.resolve(), work.resolve()])

    def test_sanitize_env_blocks_secrets_and_redirects_home(self):
        base = {
            "PATH": "/usr/bin",
            "SYSTEMROOT": r"C:\Windows",
            "GRADER_SECRET": "nope",
            "VERIFIER_LOGS": r"C:\logs\verifier",
            "SOL_TOKEN": "nope",
            "MY_API_KEY": "nope",
            "PYTHONPATH": "/bad",
        }
        extra = {
            "SAFE_FLAG": "1",
            "GRADER_SCOPE": "blocked",
            "CUSTOM_ACCESS_TOKEN": "blocked",
        }
        env = winbox.sanitize_env(base_env=base, extra_env=extra, project_dir=self.tmp / "cand")
        self.assertEqual(env["PATH"], "/usr/bin")
        self.assertEqual(env["SAFE_FLAG"], "1")
        self.assertNotIn("GRADER_SECRET", env)
        self.assertNotIn("VERIFIER_LOGS", env)
        self.assertNotIn("SOL_TOKEN", env)
        self.assertNotIn("MY_API_KEY", env)
        self.assertNotIn("GRADER_SCOPE", env)
        self.assertNotIn("CUSTOM_ACCESS_TOKEN", env)
        self.assertNotIn("PYTHONPATH", env)
        self.assertTrue(Path(env["USERPROFILE"]).is_dir())
        self.assertTrue(Path(env["TEMP"]).is_dir())

    def test_disable_opt_out_flag(self):
        self.assertTrue(winbox.is_disabled({"WINBOX_DISABLE": "1"}))
        self.assertTrue(winbox.is_disabled({"WINBOX_DISABLE": "true"}))
        self.assertFalse(winbox.is_disabled({"WINBOX_DISABLE": "0"}))
        self.assertFalse(winbox.is_disabled({}))
        with patch.object(winbox, "_is_windows", return_value=True):
            self.assertTrue(winbox.is_enabled({}))
            self.assertFalse(winbox.is_enabled({"WINBOX_DISABLE": "1"}))


class MockedWin32TokenJobAndLaunch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_job_sets_kill_on_close_limit(self):
        captured = {}

        def fake_set_info(h, info_class, ptr, size):
            captured["handle"] = h
            captured["class"] = info_class
            captured["size"] = size
            info = c.cast(ptr, c.POINTER(winbox.JobExtendedLimitInfo)).contents
            captured["flags"] = info.BasicLimitInformation.LimitFlags
            return 1

        k = _FakeDLL(
            ["CreateJobObjectW", "SetInformationJobObject"],
            {"CreateJobObjectW": 0x123400001234, "SetInformationJobObject": fake_set_info},
        )
        with patch.object(winbox, "_bind_kernel32", return_value=k):
            h = winbox.job()
        self.assertEqual(h.value, 0x123400001234)
        self.assertEqual(captured["class"], 9)
        self.assertEqual(captured["flags"], winbox.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        self.assertEqual(captured["size"], c.sizeof(winbox.JobExtendedLimitInfo))

    def test_restricted_token_denies_admins_adds_logon_and_sets_low_il(self):
        sid_map = {}
        next_ptr = [0x1000]
        captured = {}

        def fake_open_token(proc, access, out_ref):
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = 0x9001
            return 1

        def fake_conv_sid(text, out_ref):
            ptr_val = next_ptr[0]
            next_ptr[0] += 0x10
            sid_map[ptr_val] = text.value if hasattr(text, "value") else text
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = ptr_val
            return 1

        def fake_get_token_info(tok, info_class, buf, buf_len, ret_len):
            self.assertEqual(info_class, 28)
            entry = winbox.SidAndAttributes.from_buffer(buf, c.sizeof(c.c_void_p))
            entry.Sid = 0x7777
            return 1

        def fake_create_restricted(src, flags, deny_count, deny_ptr, del_count, del_ptr, res_count, res_ptr, out_ref):
            deny_arr = c.cast(deny_ptr, c.POINTER(winbox.SidAndAttributes))
            captured["deny_sids"] = [sid_map.get(deny_arr[i].Sid) for i in range(deny_count.value)]
            res_arr = c.cast(res_ptr, c.POINTER(winbox.SidAndAttributes))
            captured["restrict_sids"] = [sid_map.get(res_arr[i].Sid, res_arr[i].Sid) for i in range(res_count.value)]
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = 0x9002
            return 1

        def fake_conv_sddl(sddl, rev, out_desc, out_len):
            c.cast(out_desc, c.POINTER(c.c_void_p)).contents.value = 0x8001
            return 1

        def fake_get_dacl(desc, present, dacl, default):
            c.cast(present, c.POINTER(c.c_uint32)).contents.value = 1
            c.cast(dacl, c.POINTER(c.c_void_p)).contents.value = 0x8002
            return 1

        def fake_set_token_info(tok, info_class, ptr, size):
            if info_class == 25:
                sa = c.cast(ptr, c.POINTER(winbox.SidAndAttributes)).contents
                captured["il_sid"] = sid_map.get(sa.Sid)
                captured["il_attr"] = sa.Attributes
            return 1

        k = _FakeDLL(["CloseHandle", "LocalFree"])
        a = _FakeDLL(
            [
                "OpenProcessToken", "ConvertStringSidToSidW", "GetTokenInformation",
                "CreateRestrictedToken", "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                "GetSecurityDescriptorDacl", "SetTokenInformation", "GetLengthSid",
                "IsTokenRestricted",
            ],
            {
                "OpenProcessToken": fake_open_token,
                "ConvertStringSidToSidW": fake_conv_sid,
                "GetTokenInformation": fake_get_token_info,
                "CreateRestrictedToken": fake_create_restricted,
                "ConvertStringSecurityDescriptorToSecurityDescriptorW": fake_conv_sddl,
                "GetSecurityDescriptorDacl": fake_get_dacl,
                "SetTokenInformation": fake_set_token_info,
                "GetLengthSid": 16,
                "IsTokenRestricted": 1,
            },
        )
        scope = "S-1-5-21-10-20-30-1001"
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "account", return_value="S-1-5-21-99-88-77-1000"):
            tok = winbox.restricted_token(scope)

        self.assertEqual(tok.value, 0x9002)
        self.assertEqual(captured["deny_sids"], ["S-1-5-32-544"])
        self.assertIn(scope, captured["restrict_sids"])
        self.assertIn("S-1-5-12", captured["restrict_sids"])
        self.assertIn(0x7777, captured["restrict_sids"])  # LogonSID
        self.assertEqual(captured["il_sid"], "S-1-16-4096")
        self.assertEqual(captured["il_attr"], 0x20)

    def test_private_acl_applies_dir_and_file_sddl_and_low_il(self):
        seen = []

        def fake_conv_sddl(sddl, rev, out_desc, out_len):
            seen.append(sddl.value if hasattr(sddl, "value") else sddl)
            c.cast(out_desc, c.POINTER(c.c_void_p)).contents.value = 0x5001
            return 1

        def fake_get_dacl(desc, present, dacl, default):
            c.cast(present, c.POINTER(c.c_uint32)).contents.value = 1
            c.cast(dacl, c.POINTER(c.c_void_p)).contents.value = 0x5002
            return 1

        k = _FakeDLL(["LocalFree"])
        a = _FakeDLL(
            ["ConvertStringSecurityDescriptorToSecurityDescriptorW", "GetSecurityDescriptorDacl", "SetNamedSecurityInfoW"],
            {
                "ConvertStringSecurityDescriptorToSecurityDescriptorW": fake_conv_sddl,
                "GetSecurityDescriptorDacl": fake_get_dacl,
                "SetNamedSecurityInfoW": 0,
            },
        )
        s = _FakeDLL(["IsUserAnAdmin"], {"IsUserAnAdmin": 1})
        f = self.tmp / "file.txt"
        f.write_text("hi", encoding="utf-8")
        icacls_cmds = []

        def fake_run(cmd, **kwargs):
            icacls_cmds.append(cmd)
            return SimpleNamespace(returncode=0)

        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "_bind_shell32", return_value=s), \
             patch.object(winbox, "account", return_value="S-1-5-21-1-2-3-1000"), \
             patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}), \
             patch.object(winbox.subprocess, "run", side_effect=fake_run):
            winbox.private_acl(self.tmp, [("S-1-5-21-1-2-3-1001", "M")], low=True)
            winbox.private_acl(f, [("S-1-5-21-1-2-3-1001", "RX")], low=True)

        self.assertIn("OICI", seen[0])
        self.assertNotIn("OICI", seen[1])
        self.assertIn("(OI)(CI)L", icacls_cmds[0])
        self.assertIn("L", icacls_cmds[1])
        self.assertNotIn("(OI)(CI)L", icacls_cmds[1])

        # Non-elevated user fails closed.
        s_nonadmin = _FakeDLL(["IsUserAnAdmin"], {"IsUserAnAdmin": 0})
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "_bind_shell32", return_value=s_nonadmin), \
             patch.object(winbox, "account", return_value="S-1-5-21-1-2-3-1000"), \
             patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}):
            with self.assertRaisesRegex(RuntimeError, "WINBOX_DISABLE=1"):
                winbox.private_acl(self.tmp)

        # NT AUTHORITY\SYSTEM (S-1-5-18) is accepted as an elevated verifier host.
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "_bind_shell32", return_value=s), \
             patch.object(winbox, "account", return_value="S-1-5-18"), \
             patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}):
            winbox.private_acl(self.tmp)

    def test_restricted_token_under_system_omits_system_sid_handles_missing_logon_and_grants_window(self):
        sid_map = {}
        next_ptr = [0x2000]
        captured = {}

        def fake_open_token(proc, access, out_ref):
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = 0x9101
            return 1

        def fake_conv_sid(text, out_ref):
            ptr_val = next_ptr[0]
            next_ptr[0] += 0x10
            sid_map[ptr_val] = text.value if hasattr(text, "value") else text
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = ptr_val
            return 1

        def fake_get_token_info(tok, info_class, buf, buf_len, ret_len):
            return 0  # ERROR_NOT_FOUND (1168) for SYSTEM without LogonSID

        def fake_create_restricted(src, flags, deny_count, deny_ptr, del_count, del_ptr, res_count, res_ptr, out_ref):
            deny_arr = c.cast(deny_ptr, c.POINTER(winbox.SidAndAttributes))
            captured["deny_sids"] = [sid_map.get(deny_arr[i].Sid) for i in range(deny_count.value)]
            res_arr = c.cast(res_ptr, c.POINTER(winbox.SidAndAttributes))
            captured["restrict_sids"] = [sid_map.get(res_arr[i].Sid, res_arr[i].Sid) for i in range(res_count.value)]
            c.cast(out_ref, c.POINTER(c.c_void_p)).contents.value = 0x9102
            return 1

        def fake_conv_sddl(sddl, rev, out_desc, out_len):
            captured["default_dacl_sddl"] = sddl.value if hasattr(sddl, "value") else sddl
            c.cast(out_desc, c.POINTER(c.c_void_p)).contents.value = 0x8101
            return 1

        def fake_get_dacl(desc, present, dacl, default):
            c.cast(present, c.POINTER(c.c_uint32)).contents.value = 1
            c.cast(dacl, c.POINTER(c.c_void_p)).contents.value = 0x8102
            return 1

        k = _FakeDLL(["CloseHandle", "LocalFree"])
        a = _FakeDLL(
            [
                "OpenProcessToken", "ConvertStringSidToSidW", "GetTokenInformation",
                "CreateRestrictedToken", "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                "GetSecurityDescriptorDacl", "SetTokenInformation", "GetLengthSid",
                "IsTokenRestricted",
            ],
            {
                "OpenProcessToken": fake_open_token,
                "ConvertStringSidToSidW": fake_conv_sid,
                "GetTokenInformation": fake_get_token_info,
                "CreateRestrictedToken": fake_create_restricted,
                "ConvertStringSecurityDescriptorToSecurityDescriptorW": fake_conv_sddl,
                "GetSecurityDescriptorDacl": fake_get_dacl,
                "GetLengthSid": 16,
                "IsTokenRestricted": 1,
            },
        )
        scope = "S-1-5-21-10-20-30-1001"
        window_grants = []
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "account", return_value="S-1-5-18"), \
             patch.object(winbox.c, "get_last_error", return_value=1168, create=True), \
             patch.object(winbox, "_grant_window_access", side_effect=window_grants.append):
            tok = winbox.restricted_token(scope)

        self.assertEqual(tok.value, 0x9102)
        self.assertEqual(captured["deny_sids"], ["S-1-5-32-544"])
        self.assertNotIn("S-1-5-18", captured["restrict_sids"])
        self.assertIn(scope, captured["restrict_sids"])
        self.assertIn("S-1-5-12", captured["restrict_sids"])
        self.assertEqual(captured["default_dacl_sddl"], f"D:(A;;GA;;;SY)(A;;GA;;;{scope})")
        self.assertEqual(window_grants, [scope])

        # Non-SYSTEM account still fails closed on ERROR_NOT_FOUND (1168).
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "account", return_value="S-1-5-21-99-88-77-1000"), \
             patch.object(winbox.c, "get_last_error", return_value=1168, create=True):
            with self.assertRaises(OSError):
                winbox.restricted_token(scope)

    def test_grant_window_access_preserves_sddl_is_idempotent_and_validates_sid(self):
        with self.assertRaises(ValueError):
            winbox._grant_window_access("not-a-sid")

        scope = "S-1-5-21-10-20-30-1001"
        existing = {0x3001: "D:(A;;GA;;;SY)", 0x3002: f"D:(A;;GA;;;SY)(A;;0x000201FF;;;{scope})"}
        sddl_bufs = {}
        applied = []

        def fake_get_sec_info(h, obj_type, sec_info, o, g, dacl_ref, sacl, sd_ref):
            c.cast(sd_ref, c.POINTER(c.c_void_p)).contents.value = h.value
            return 0

        def fake_sd_to_sddl(sd, rev, sec_info, out_ptr, out_len):
            buf = c.create_unicode_buffer(existing[sd.value])
            sddl_bufs[c.addressof(buf)] = buf
            c.cast(out_ptr, c.POINTER(c.c_void_p)).contents.value = c.addressof(buf)
            return 1

        def fake_sddl_to_sd(sddl, rev, out_sd, out_len):
            applied.append(sddl.value if hasattr(sddl, "value") else sddl)
            c.cast(out_sd, c.POINTER(c.c_void_p)).contents.value = 0x4001
            return 1

        def fake_get_dacl(desc, present, dacl, default):
            c.cast(present, c.POINTER(c.c_uint32)).contents.value = 1
            c.cast(dacl, c.POINTER(c.c_void_p)).contents.value = 0x4002
            return 1

        k = _FakeDLL(["GetCurrentThreadId", "LocalFree"], {"GetCurrentThreadId": 42})
        a = _FakeDLL(
            [
                "GetSecurityInfo", "SetSecurityInfo",
                "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                "GetSecurityDescriptorDacl",
            ],
            {
                "GetSecurityInfo": fake_get_sec_info,
                "SetSecurityInfo": 0,
                "ConvertSecurityDescriptorToStringSecurityDescriptorW": fake_sd_to_sddl,
                "ConvertStringSecurityDescriptorToSecurityDescriptorW": fake_sddl_to_sd,
                "GetSecurityDescriptorDacl": fake_get_dacl,
            },
        )
        u = _FakeDLL(
            ["GetProcessWindowStation", "GetThreadDesktop"],
            {"GetProcessWindowStation": 0x3001, "GetThreadDesktop": 0x3002},
        )
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "_bind_user32", return_value=u):
            winbox._grant_window_access(scope)

        # WindowStation updated, Desktop skipped because scope already present.
        self.assertEqual(applied, [f"D:(A;;GA;;;SY)(A;;0x0002037F;;;{scope})"])
        self.assertEqual(len(a.SetSecurityInfo.calls), 1)
        self.assertGreaterEqual(len(k.LocalFree.calls), 5)

    def test_run_isolated_sets_job_list_std_handles_and_timeout(self):
        attrs = []
        launch_info = {}

        def fake_init_attr(buf, count, flags, size_ref):
            if buf is None:
                c.cast(size_ref, c.POINTER(c.c_size_t)).contents.value = 64
                return 0
            return 1

        def fake_update_attr(buf, flags, attr, val_ptr, size, prev, ret):
            attrs.append(attr)
            return 1

        def fake_get_handle_info(h, flags_ref):
            c.cast(flags_ref, c.POINTER(c.c_uint32)).contents.value = winbox.HANDLE_FLAG_INHERIT
            return 1

        def fake_create_proc(tok, app, cmdline, pa, ta, inherit, flags, env_blk, cwd, si_ref, pi_ref):
            launch_info["inherit"] = inherit
            launch_info["flags"] = flags.value
            si = c.cast(si_ref, c.POINTER(winbox.StartupInfoExW)).contents
            launch_info["si_flags"] = si.dwFlags
            pi = c.cast(pi_ref, c.POINTER(winbox.ProcessInfo)).contents
            pi.hProcess = 0xAA01
            pi.hThread = 0xAA02
            return 1

        def fake_get_exit_code(h, code_ref):
            c.cast(code_ref, c.POINTER(c.c_uint32)).contents.value = 7
            return 1

        def fake_query_job(h, cls, buf_ref, size, ret):
            return 1

        k = _FakeDLL(
            [
                "GetStdHandle", "GetHandleInformation", "SetHandleInformation",
                "InitializeProcThreadAttributeList", "UpdateProcThreadAttribute",
                "DeleteProcThreadAttributeList", "CloseHandle", "WaitForSingleObject",
                "GetExitCodeProcess", "TerminateJobObject", "QueryInformationJobObject",
            ],
            {
                "GetStdHandle": lambda w: {0xFFFFFFF6: 0x101, 0xFFFFFFF5: 0x102, 0xFFFFFFF4: 0x103}.get(w.value, 0),
                "GetHandleInformation": fake_get_handle_info,
                "InitializeProcThreadAttributeList": fake_init_attr,
                "UpdateProcThreadAttribute": fake_update_attr,
                "WaitForSingleObject": 0,
                "GetExitCodeProcess": fake_get_exit_code,
                "QueryInformationJobObject": fake_query_job,
            },
        )
        a = _FakeDLL(["CreateProcessAsUserW"], {"CreateProcessAsUserW": fake_create_proc})

        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "restricted_token", return_value=c.c_void_p(0xB001)), \
             patch.object(winbox, "job", return_value=c.c_void_p(0xC001)):
            rc = winbox.run_isolated(["game.exe", "-nullrhi"], cwd=str(self.tmp), env={"PATH": "C:\\"}, scope="S-1-5-21-1-2-3-1001", timeout_s=10)

        self.assertEqual(rc, 7)
        self.assertEqual(launch_info["inherit"], 1)
        self.assertEqual(launch_info["flags"], winbox.EXTENDED_STARTUPINFO_PRESENT | winbox.CREATE_UNICODE_ENVIRONMENT)
        self.assertTrue(launch_info["si_flags"] & winbox.STARTF_USESTDHANDLES)
        self.assertIn(winbox.PROC_THREAD_ATTRIBUTE_JOB_LIST, attrs)
        self.assertIn(winbox.PROC_THREAD_ATTRIBUTE_HANDLE_LIST, attrs)
        self.assertTrue(k.TerminateJobObject.calls)

        # Timeout path returns EXIT_TIMEOUT (124) and terminates the Job Object.
        k.WaitForSingleObject = _FakeFn(return_value=winbox.WAIT_TIMEOUT)
        k.TerminateJobObject.calls.clear()
        with patch.object(winbox, "_bind_kernel32", return_value=k), \
             patch.object(winbox, "_bind_advapi32", return_value=a), \
             patch.object(winbox, "restricted_token", return_value=c.c_void_p(0xB001)), \
             patch.object(winbox, "job", return_value=c.c_void_p(0xC001)):
            rc_timeout = winbox.run_isolated(["game.exe"], cwd=str(self.tmp), env={"PATH": "C:\\"}, scope="S-1-5-21-1-2-3-1001", timeout_s=1)
        self.assertEqual(rc_timeout, winbox.EXIT_TIMEOUT)
        self.assertTrue(k.TerminateJobObject.calls)


class PreflightAndCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_preflight_disabled_and_non_windows(self):
        with patch.dict(os.environ, {"WINBOX_DISABLE": "1"}):
            res = winbox.preflight_isolation(grader_root=self.tmp, logs_root=self.tmp / "logs")
            self.assertEqual(res["mode"], "disabled")
        with patch.dict(os.environ, {}, clear=False), patch.object(winbox, "_is_windows", return_value=False):
            os.environ.pop("WINBOX_DISABLE", None)
            res = winbox.preflight_isolation(grader_root=self.tmp, logs_root=self.tmp / "logs")
            self.assertEqual(res["mode"], "non-windows")

    def test_preflight_isolation_fail_closed_on_acl_breach(self):
        grader = self.tmp / "grader"
        logs = self.tmp / "verifier"
        cand = self.tmp / "cand"
        grader.mkdir()
        (grader / "grade.py").write_text("# grader", encoding="utf-8")
        acl_calls = []

        def fake_acl(path, rights=(), low=False):
            acl_calls.append((Path(path).resolve(), rights, low))

        ok_runner = MagicMock(return_value=SimpleNamespace(returncode=0, stdout="", stderr=""))
        with patch.dict(os.environ, {}, clear=False), \
             patch.object(winbox, "_is_windows", return_value=True), \
             patch.object(winbox, "_bind_kernel32"), \
             patch.object(winbox, "_bind_advapi32"), \
             patch.object(winbox, "private_acl", side_effect=fake_acl):
            os.environ.pop("WINBOX_DISABLE", None)
            res = winbox.preflight_isolation(grader_root=grader, logs_root=logs, cand_dir=cand, runner=ok_runner)
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "restricted_token_low_il")
            # Grader + logs denied (rights=()), cand granted (rights=[(scope, "M")], low=True).
            denied = [p for p, rights, _ in acl_calls if not rights]
            granted = [p for p, rights, low in acl_calls if rights and low]
            self.assertIn(grader.resolve(), denied)
            self.assertIn(logs.resolve(), denied)
            self.assertIn(cand.resolve(), granted)

            # Breach (exit 42) fails closed.
            breach_runner = MagicMock(return_value=SimpleNamespace(returncode=42, stdout="", stderr="ACL_BREACH:read:grade.py\n"))
            with self.assertRaisesRegex(RuntimeError, "ACL denial failed"):
                winbox.preflight_isolation(grader_root=grader, logs_root=logs, cand_dir=cand, runner=breach_runner)

            # Unexpected launcher failure also fails closed.
            fail_runner = MagicMock(return_value=SimpleNamespace(returncode=125, stdout="", stderr="setup failed"))
            with self.assertRaisesRegex(RuntimeError, "preflight probe failed"):
                winbox.preflight_isolation(grader_root=grader, logs_root=logs, cand_dir=cand, runner=fail_runner)

    def test_wrap_windows_cmd_respects_enabled_and_disabled(self):
        with patch.object(winbox, "_is_windows", return_value=True), patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WINBOX_DISABLE", None)
            wrapped = winbox.wrap_windows_cmd(["game.exe", "-nullrhi"], timeout_s=60, project=self.tmp, writable=[self.tmp])
            self.assertIn("-I", wrapped)
            self.assertIn("run", wrapped)
            self.assertIn("--", wrapped)
            cut = wrapped.index("--")
            self.assertEqual(wrapped[cut + 1:], ["game.exe", "-nullrhi"])

            os.environ["WINBOX_DISABLE"] = "1"
            plain = winbox.wrap_windows_cmd(["game.exe", "-nullrhi"], timeout_s=60, project=self.tmp)
            self.assertEqual(plain, ["game.exe", "-nullrhi"])


if __name__ == "__main__":
    unittest.main()
