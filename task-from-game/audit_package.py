"""Pre-submission static and packaging audit for game task packages.

Inspects a task package directory without importing or executing any code inside
it. Checks five areas:
  1. Grader AST and source anti-patterns (stage/double floor, @gated zeroing,
     global multiplicative rescaling, expanduser/home mutation, hardcoded GPU
     models, personal home paths).
  2. Windows test.bat launcher contract (-I isolated Python mode, pre-run and
     failure-branch cleanup of stale reward/score/status files, no premature
     reward write).
  3. Rubric gradient tier reachability for N-subcheck items.
  4. Public-contract text and binary leak scan (rubric IDs, weight/point and
     grader files in public docs; personal/build paths in PNG tEXt/iTXt/zTXt
     chunks and ASCII/binary FBX files under environment/inputs/).
  5. Single-version evidence and packaging reconciliation (task.toml metadata,
     SHA256SUMS integrity, reward/score/summary agreement, duplicate/mixed
     answer versions, and optional ffprobe gameplay video verification).
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tomllib
from urllib.parse import unquote
import zlib

from runner_preflight import buyer_environment, check_environment_file, check_projects

# Bundled third-party / starter trees inside tests/ that are not authored grader code.
_EXCLUDED_GRADER_PREFIXES = (
    "tests/python/lib/",
    "tests/blender/",
    "tests/vendor/",
    "tests/reference/files/",
    "tests/start/source/",
    "tests/start/scripts/",
)
_SKIP_DIR_NAMES = frozenset(("__pycache__", ".git", "node_modules"))

_STANDARD_TIERS = ("0", "0.25", "0.5", "0.75", "1")
_SCORE_VAR_RE = re.compile(
    r"earned|penalt|minus|score|total|core|loss|deduct|reward|points|credit|net",
    re.I,
)
_AGGREGATE_NAME_RE = re.compile(r"^(?:score|reward|total|points|final_score|final_reward|net_score)$", re.I)
_GLOBAL_SCALE_RE = re.compile(r"\b(?:play_share|built_full|global_scale|score_multiplier)\b")
_GPU_MODEL_RE = re.compile(
    r"""(?i)\b(?:nvidia\s+(?:l4|t4|a10g?|a100|h100|v100|rtx\s*\d{3,4}|gtx\s*\d{3,4}|geforce|quadro)"""
    r"""|tesla\s+[a-z]\d+|rtx\s*\d{3,4}(?:\s*ti)?|radeon\s+rx\s*\d{3,4})\b"""
    r"""|\bgpu\b[^\n]{0,25}['"](?:L4|T4|A100|H100|RTX\s*\d{3,4})['"]"""
)
_PERSONAL_PATH_RE = re.compile(
    r"""(?:[A-Za-z]:[\\/]+Users[\\/]+[^\s'"\\/\x00]+|(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9._-]+)"""
)
_BINARY_LEAK_PATH_RE = re.compile(
    r"""(?i)(?:[A-Za-z]:[\\/]+Users[\\/]+[^\s'"\\/\x00]+"""
    r"""|(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9._-]+"""
    r"""|[A-Za-z]:[\\/]+(?:Work|Projects|Desktop|Documents|Downloads)[\\/]+[^\s'"\\/\x00]+"""
    r"""|(?:^|[\\/])(?:Intermediate|DerivedDataCache|solution[\\/]project|tests[\\/]grader)(?:[\\/]|$))"""
)

# Public-contract text leak patterns
_PUBLIC_TEXT_EXTS = frozenset((".md", ".txt", ".rst", ".json", ".toml", ".yaml", ".yml", ".csv", ".ini"))
_RUBRIC_ID_RE = re.compile(r"(?<![A-Za-z0-9])R(?:0[1-9]|[1-9]\d)(?!\d)")
_WEIGHT_LEAK_RE = re.compile(
    r"(?:weight|权重|扣分|worth)\s*[:= ]*[+-]?\d+|(?:[+-]|\b)(?:10|7|3)\s*(?:pts\b|points\b|分(?!钟))",
    re.I,
)
_GRADER_FILE_RE = re.compile(r"\b(?:grade\.py|score\.py|checks\.py|rubric\.json|test\.(?:bat|ps1|sh)|tests[/\\]grader)\b", re.I)
_SCORING_CONTEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])R(?:0[1-9]|[1-9]\d)(?!\d)|rubric|reward|\bscor(?:e|ing)|tier|penalt|deduct|threshold"
    r"|[五六56][- ]?(?:档|band)|points?\b|pts\b|评分|得分|扣分|分值|分档|阈值|档位|\d+\s*分\b",
    re.I,
)

# Answer version / retired archive detection
_ANSWER_WORD = r"(?:answers?|handbacks?|答案|作答)"
_VERSION_TOKEN = r"(?:v?\d+\.\d+\.\d+|v\d+)"
_ANSWER_NAMED_RE = re.compile(rf"(?:^|/){_ANSWER_WORD}(?:[./_-]|$)", re.I)
_ANSWER_VERSIONED_RE = re.compile(
    rf"(?:^|/)(?:{_ANSWER_WORD}[./_-]({_VERSION_TOKEN})|({_VERSION_TOKEN})/{_ANSWER_WORD})(?=[./_?#&-]|$)",
    re.I,
)
_RETIRED_DIR_RE = re.compile(
    r"(?:^|/)(?:old|history|archives?|archived|appendix|backup|prior|superseded)(?:/|$)",
    re.I,
)
_OUTPUT_ARTIFACT_RE = re.compile(
    r"(?:reward|report|score|results?|summary|grade|items|trajectory|status|recording)"
    r"(?:[._-].*)?\.(?:jsonl?|txt|mp4|webm|csv|pdf|html|zip)$",
    re.I,
)

_REQUIRED_TOML_META = (
    "task_id",
    "task_version",
    "category",
    "ue_version",
    "development_type",
    "expert_time_minutes",
)
_PLACEHOLDER_VALUES = frozenset(("", "fill", "todo", "tbd", "changeme", "xxx"))
_VIDEO_EXTS = frozenset((".mp4", ".webm", ".mov", ".mkv"))
_MIN_VIDEO_DURATION_S = 60.0
_MAX_VIDEO_WIDTH = 1200
_MAX_VIDEO_HEIGHT = 675


@dataclass(frozen=True)
class Finding:
    category: str
    code: str
    severity: str
    path: str
    message: str
    line: int | None = None
    evidence: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "category": self.category,
            "code": self.code,
            "severity": self.severity,
            "path": self.path,
            "message": self.message,
        }
        if self.line is not None:
            out["line"] = self.line
        if self.evidence:
            out["evidence"] = self.evidence
        return out


def _is_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _iter_package_files(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = _rel_posix(p, root)
        parts = set(rel.split("/"))
        if parts & _SKIP_DIR_NAMES:
            continue
        yield rel, p


def _is_grader_source(rel: str) -> bool:
    low = rel.lower()
    if not low.startswith("tests/"):
        return False
    if low.startswith(_EXCLUDED_GRADER_PREFIXES):
        return False
    return low.endswith((".py", ".bat", ".ps1", ".sh"))


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


# ---------------------------------------------------------------------------
# 1. Grader AST and source anti-pattern checks
# ---------------------------------------------------------------------------


class _FloorFlow(ast.NodeVisitor):
    """Track score arithmetic and max(0, ...) clamps through local assignments."""

    def __init__(self, emit):
        self.emit = emit
        self.names: dict[str, tuple[bool, int | None]] = {}

    def visit_FunctionDef(self, node: ast.FunctionDef):
        local = _FloorFlow(self.emit)
        for stmt in node.body:
            local.visit(stmt)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Name(self, node: ast.Name):
        if isinstance(node.ctx, ast.Load):
            is_score = bool(_SCORE_VAR_RE.search(node.id))
            return self.combine([(is_score, None), self.names.get(node.id)])
        return None

    def visit_Assign(self, node: ast.Assign):
        value = self.visit(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.names[target.id] = value or (False, None)

    def visit_AnnAssign(self, node: ast.AnnAssign):
        if node.value is not None and isinstance(node.target, ast.Name):
            self.names[node.target.id] = self.visit(node.value) or (False, None)

    def visit_AugAssign(self, node: ast.AugAssign):
        if isinstance(node.target, ast.Name):
            name = node.target.id
            self.names[name] = self.combine([self.names.get(name), self.visit(node.value)])

    @staticmethod
    def combine(values) -> tuple[bool, int | None]:
        flows = [v for v in values if v]
        return (
            any(score for score, _ in flows),
            next((line for _, line in flows if line is not None), None),
        )

    def generic_visit(self, node: ast.AST):
        values = [self.visit(child) for child in ast.iter_child_nodes(node)]
        if isinstance(node, ast.expr):
            return self.combine(values)
        return None

    @staticmethod
    def _is_zero_const(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value == 0

    def visit_Call(self, node: ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "max" and len(node.args) == 2:
            expr = None
            if self._is_zero_const(node.args[0]):
                expr = node.args[1]
            elif self._is_zero_const(node.args[1]):
                expr = node.args[0]
            if expr is not None:
                is_score, first_line = self.visit(expr) or (False, None)
                if first_line is not None:
                    self.emit(
                        "double_floor",
                        node.lineno,
                        f"Score is floored at zero more than once (first floor at line {first_line})",
                        first_line=first_line,
                    )
                elif (
                    is_score
                    and isinstance(expr, ast.BinOp)
                    and isinstance(expr.op, ast.Sub)
                    and re.search(r"stage|earned|minus|penalt|deduct|loss", ast.unparse(expr), re.I)
                ):
                    self.emit(
                        "stage_floor",
                        node.lineno,
                        "Intermediate stage or earned-minus-penalty subtotal is floored at zero before final aggregation",
                    )
                return is_score, (node.lineno if is_score else None)
        return self.generic_visit(node)


def _safe_unix_fallback_nodes(tree: ast.AST) -> set[ast.AST]:
    safe: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and ast.unparse(node.test) in ("os.name != 'nt'", "sys.platform != 'win32'"):
            for stmt in node.body:
                if isinstance(stmt, ast.Return) and all(
                    ast.unparse(c.func) in ("os.path.join", "os.path.expanduser", "expanduser", "Path")
                    for c in ast.walk(stmt)
                    if isinstance(c, ast.Call)
                ):
                    safe.update(ast.walk(stmt))
    return safe


def _check_windows_calls(tree, rel, emit, captures):
    """Only follow direct calls and simple local assignments. Never import a grader."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def enclosing(node):
        while node in parents:
            node = parents[node]
            yield node
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                break

    def name(call):
        if isinstance(call, ast.Call):
            if isinstance(call.func, ast.Attribute):
                return call.func.attr
            if isinstance(call.func, ast.Name):
                return call.func.id
        return ""

    def assigned(expr):
        if not isinstance(expr, ast.Name):
            return expr
        stmt = next((p for p in enclosing(expr) if isinstance(p, ast.stmt)), None)
        block = getattr(parents.get(stmt), "body", None)
        if isinstance(block, list) and stmt in block:
            for prev in reversed(block[:block.index(stmt)]):
                if not isinstance(prev, ast.Assign) or len(prev.targets) != 1:
                    break
                if isinstance(prev.targets[0], ast.Name) and prev.targets[0].id == expr.id:
                    return prev.value
        return expr

    class_arg = {"CreateWindowExW": 1, "CreateWindowExA": 1, "CreateWindowW": 0, "CreateWindowA": 0}
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            pair = [assigned(node.left), assigned(node.comparators[0])]
            for window, hit in (pair, pair[::-1]):
                offset = class_arg.get(name(window))
                if name(hit) != "WindowFromPoint" or offset is None or len(window.args) < offset + 3:
                    continue
                cls, style = window.args[offset], window.args[offset + 2]
                if (isinstance(cls, ast.Constant) and cls.value in ("STATIC", "Static", "static")
                        and isinstance(style, ast.Constant) and type(style.value) is int and not style.value & 0x100):
                    emit("static_hit_test", window.lineno, "WindowFromPoint skips STATIC without SS_NOTIFY")
        if not isinstance(node, ast.Call):
            continue
        fn = name(node)
        if fn in ("wrap_windows_cmd", "run_restricted", "spawn_restricted") and node.args:
            cmd = assigned(node.args[0])
            if isinstance(cmd, (ast.List, ast.Tuple)):
                for flag, value in zip(cmd.elts, cmd.elts[1:]):
                    if (isinstance(flag, ast.Constant) and flag.value == "--owner-pid"
                            and ast.unparse(value) in ("str(os.getpid())", "os.getpid()")):
                        emit("restricted_owner_pid", node.lineno, "Restricted helper may not open the grader PID")
        if fn in ("GetDC", "PrintWindow") and node.args:
            screen = fn == "GetDC" and ast.unparse(node.args[0]) in ("None", "0")
            captures.setdefault("screen" if screen else "window", (rel, node.lineno))
        if fn == "grab" and ast.unparse(node.func) in ("ImageGrab.grab", "PIL.ImageGrab.grab"):
            captures.setdefault("screen", (rel, node.lineno))
        if fn in ("read_text", "read_bytes", "open"):
            path = node.func.value if isinstance(node.func, ast.Attribute) else next(iter(node.args), None)
            if not path or not any(isinstance(n, ast.Constant) and n.value == "status.jsonl" for n in ast.walk(path)):
                continue
            if fn == "open":
                args = node.args if isinstance(node.func, ast.Attribute) else node.args[1:]
                if any(k.arg == "mode" for k in node.keywords) or (args and ast.unparse(args[0]) not in ("'r'", "'rb'")):
                    continue
            scope = list(enclosing(node))
            if any(isinstance(n, (ast.Try, ast.TryStar)) for n in scope):
                continue
            for loop in scope:
                if isinstance(loop, ast.While) and any(
                    isinstance(c, ast.Compare) and name(c.left) == "poll" and len(c.ops) == 1
                    and isinstance(c.ops[0], ast.Is) and ast.unparse(c.comparators[0]) == "None"
                    for c in ast.walk(loop.test)
                ):
                    emit("live_status_read", node.lineno, "Retry sharing violations and incomplete rows during play")
                    break


def _check_python_ast(rel: str, text: str, findings: list[Finding], captures: dict) -> None:
    try:
        tree = ast.parse(text, filename=rel)
        compile(tree, rel, "exec", dont_inherit=True)
    except SyntaxError as exc:
        findings.append(
            Finding(
                "grader_ast",
                "syntax_error",
                "error",
                rel,
                f"Python syntax error: {exc.msg}",
                line=exc.lineno,
            )
        )
        return

    def emit(code: str, line: int | None, message: str, **evidence: object) -> None:
        findings.append(Finding("grader_ast", code, "error", rel, message, line=line, evidence=dict(evidence)))

    _check_windows_calls(tree, rel, emit, captures)
    _FloorFlow(emit).visit(tree)
    safe_nodes = _safe_unix_fallback_nodes(tree)

    for node in ast.walk(tree):
        # @gated decorator zeroing
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                dec_name = ast.unparse(target).split(".")[-1]
                if dec_name == "gated":
                    emit(
                        "gated_decorator",
                        dec.lineno,
                        f"Function '{node.name}' uses @gated decorator which can zero unrelated credit",
                    )

        # binary_reward = True
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if (
                    isinstance(tgt, ast.Name)
                    and tgt.id == "binary_reward"
                    and isinstance(node.value, ast.Constant)
                    and node.value.value is True
                ):
                    emit("binary_reward", node.lineno, "binary_reward=True collapses graded scoring to all-or-nothing")

        # Global multiplicative rescaling:
        #   - score *= ... / reward *= ... / total *= ... / points *= ...
        #   - score = score * ...
        #   - multiplying by play_share / built_full / score_multiplier
        if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Mult):
            if isinstance(node.target, ast.Name) and _AGGREGATE_NAME_RE.match(node.target.id):
                emit(
                    "global_rescale",
                    node.lineno,
                    f"Aggregate '{node.target.id}' is rescaled multiplicatively ({ast.unparse(node)})",
                )
            elif _GLOBAL_SCALE_RE.search(ast.unparse(node)):
                emit(
                    "global_rescale",
                    node.lineno,
                    f"Global multiplicative rescaling factor in {ast.unparse(node)}",
                )
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Mult):
            rhs_src = ast.unparse(node.value)
            lhs_names = {t.id for t in node.targets if isinstance(t, ast.Name)}
            rhs_names = {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)}
            if any(_AGGREGATE_NAME_RE.match(name) for name in (lhs_names & rhs_names)):
                emit(
                    "global_rescale",
                    node.lineno,
                    f"Aggregate score rescaled multiplicatively ({ast.unparse(node)})",
                )
            elif _GLOBAL_SCALE_RE.search(rhs_src):
                emit(
                    "global_rescale",
                    node.lineno,
                    f"Global multiplicative rescaling factor in {ast.unparse(node)}",
                )
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            src = ast.unparse(node)
            if _GLOBAL_SCALE_RE.search(src):
                emit(
                    "global_rescale",
                    node.lineno,
                    f"Global multiplicative rescaling factor in {src}",
                )

        # expanduser('~') / Path.home() host mutation
        if isinstance(node, ast.Call) and node not in safe_nodes:
            func_name = ast.unparse(node.func)
            tail = func_name.split(".")[-1]
            if tail == "expanduser" and (not node.args or ast.unparse(node.args[0]).startswith(("'~", '"~'))):
                emit(
                    "expanduser_home",
                    node.lineno,
                    f"Uses {func_name}() which targets the host user home directory",
                )
            elif func_name.endswith(".home") and func_name.split(".")[-2:] in (["Path", "home"], ["pathlib", "home"]):
                emit(
                    "expanduser_home",
                    node.lineno,
                    f"Uses {func_name}() which targets the host user home directory",
                )


def check_grader_ast(root: Path, files: list[tuple[str, Path]], findings: list[Finding]) -> None:
    captures = {}
    for rel, path in files:
        if not _is_grader_source(rel):
            continue
        try:
            if rel.lower().endswith(".py"):
                text = path.read_text(encoding="utf-8-sig")
                _check_python_ast(rel, text, findings, captures)
            else:
                text = _read_text(path)
        except (OSError, ValueError, RecursionError, OverflowError) as exc:
            findings.append(Finding("grader_ast", "unreadable_file", "error", rel, str(exc)))
            continue

        # Line-level checks for hardcoded GPU model names and personal home paths
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith(("#", "rem ", "REM ", "::")):
                continue
            if m := _GPU_MODEL_RE.search(line):
                findings.append(
                    Finding(
                        "grader_ast",
                        "hardcoded_gpu",
                        "error",
                        rel,
                        f"Hardcoded GPU model reference '{m.group(0)}' breaks hardware portability",
                        line=lineno,
                    )
                )
            if m := _PERSONAL_PATH_RE.search(line):
                findings.append(
                    Finding(
                        "grader_ast",
                        "personal_path",
                        "error",
                        rel,
                        "Hardcoded personal user home path detected",
                        line=lineno,
                        evidence={"match": m.group(0)},
                    )
                )


    if "window" in captures and "screen" not in captures:
        rel, line = captures["window"]
        findings.append(Finding("grader_ast", "window_capture", "warning", rel,
                                "Window-only capture can freeze. Verify changing composed frames.", line=line))


# ---------------------------------------------------------------------------
# 2. test.bat launcher contract check
# ---------------------------------------------------------------------------

_REQUIRED_CLEANUP_FILES = ("reward.json", "score.json", "status.json")


def _strip_batch_comments(text: str) -> list[tuple[int, str]]:
    out = []
    for idx, raw in enumerate(text.splitlines(), 1):
        stripped = raw.lstrip()
        if not stripped or stripped.startswith("::") or re.match(r"(?i)^@?rem(?:\s|$)", stripped):
            continue
        out.append((idx, raw))
    return out


def _batch_deleted_targets(body: str) -> set[str]:
    """Return normalized filenames deleted by del/erase (including simple FOR loops) before exit/goto."""
    low = body.lower()
    # Expand simple FOR %%F in (...) do (...) statements
    loop_re = re.compile(r"(?m)^[ \t]*@?for +%%(\w) +in +\(([^()\n]+)\) +do +(?:\(([^)]*)\)|([^\n]*))")

    def _expand(match: re.Match) -> str:
        var = "%%" + match.group(1)
        items = [tok.strip('"').strip("'") for tok in match.group(2).split() if tok.strip()]
        cmd = match.group(3) or match.group(4) or ""
        return "\n".join(cmd.replace(var, item) for item in items[:32])

    expanded = loop_re.sub(_expand, low)
    targets: set[str] = set()
    for line in expanded.splitlines():
        if re.match(r"\s*@?(?:exit|goto)\b", line):
            break
        # Split chained & commands cleanly
        for part in re.split(r"(?<![>])&+(?![>])", line):
            m = re.match(r'\s*@?(?:if +exist +(?:"[^"]+"|\S+) +)?(?:del|erase)\b\s+([^|>]+)', part)
            if not m:
                continue
            args = m.group(1)
            for token in re.findall(r'"([^"]+)"|(\S+)', args):
                raw_tok = (token[0] or token[1]).strip()
                if raw_tok.startswith("/"):
                    continue
                leaf = raw_tok.replace("\\", "/").rsplit("/", 1)[-1]
                targets.add(leaf)
    return targets


def _covers_required_cleanups(targets: set[str]) -> list[str]:
    missing = []
    if "*" in targets or "*.*" in targets or "*.json" in targets:
        return []
    for name in _REQUIRED_CLEANUP_FILES:
        stem = name.split(".", 1)[0]
        if name not in targets and f"{stem}.*" not in targets:
            missing.append(name)
    return missing


def _extract_batch_failure_branch(after_lower: str) -> tuple[bool, str]:
    """Locate the non-zero failure branch after the Python invocation and return (exits_nonzero, body)."""
    aliases: set[str] = set()
    offset = 0
    tail = None
    rc_pattern = r"(?:errorlevel|[%!]errorlevel[%!])"
    for line in after_lower.splitlines(keepends=True):
        start = offset
        offset += len(line)
        if re.match(r"\s*@?(?:exit|goto)\b", line):
            # A bare exit/goto without checking errorlevel is not a failure branch
            continue
        if assign := re.match(r'\s*@?set +"?(\w+)=([^"\s]*)', line):
            if assign.group(2) == "%errorlevel%":
                aliases.add(assign.group(1))
            else:
                aliases.discard(assign.group(1))
            continue
        rc_pattern = r"(?:errorlevel|[%!](?:" + "|".join(["errorlevel", *sorted(aliases)]) + r")[%!])"
        # Pattern A: explicit error branch (if errorlevel 1 / if not "%RC%"=="0" / if %RC% neq 0)
        branch = re.match(
            rf'\s*@?if +(?:errorlevel +1|"?{rc_pattern}"? +neq +"?0"?|not +"?{rc_pattern}"? *== *"?0"?) +',
            line,
        )
        if branch:
            tail = after_lower[start + branch.end() :]
            break
        # Pattern B: success early exit (`if "%RC%"=="0" ... exit /b 0`) followed by fallthrough failure block
        success_guard = re.match(
            rf'\s*@?if +"?{rc_pattern}"? *== *"?0"? +.*\bexit +(?:/b +)?0\b',
            line,
        )
        if success_guard:
            tail = after_lower[offset:]
            break

    if tail is None:
        return False, ""

    if jump := re.match(r"goto +:?([\w.-]+)", tail):
        label = re.search(r"(?m)^\s*:" + re.escape(jump.group(1)) + r"\s*$", after_lower)
        if not label:
            return False, ""
        body = after_lower[label.end() :]
    elif tail.startswith("("):
        depth = 1
        body = ""
        for pos, ch in enumerate(tail[1:], 1):
            depth += (ch == "(") - (ch == ")")
            if depth == 0:
                body = re.sub(r"(?<![>])&(?!&)", "\n", tail[1:pos])
                break
        if depth != 0:
            return False, ""
    else:
        body = tail

    stop = re.search(r"(?m)^\s*@?exit\b[^\n]*", body)
    if not stop:
        return False, body
    exit_line = stop.group(0)
    nonzero_exit = bool(re.fullmatch(r"\s*@?exit +(?:/b +)?(?:[1-9]\d*|" + rc_pattern + r")\s*", exit_line))
    return nonzero_exit, body[: stop.start()]


def check_launcher(root: Path, findings: list[Finding]) -> None:
    bat_path = root / "tests/test.bat"
    sh_path = root / "tests/test.sh"
    if not bat_path.is_file():
        if not sh_path.is_file():
            findings.append(
                Finding(
                    "launcher",
                    "missing_launcher",
                    "error",
                    "tests/test.bat",
                    "Missing verifier launcher (expected tests/test.bat or tests/test.sh)",
                )
            )
        return

    rel = "tests/test.bat"
    raw_text = _read_text(bat_path)
    active_lines = _strip_batch_comments(raw_text)
    stripped_text = "\n".join(line for _, line in active_lines)

    # Check premature zero reward write before Python runs
    py_re = re.compile(r"""(?:^|[\s"'\\/])python(?:3(?:\.\d+)?|\.exe)?(?:["']|\s|$)""", re.I)
    first_py_idx = None
    first_py_line = None
    first_py_lineno = None
    for idx, (lineno, line) in enumerate(active_lines):
        if py_re.search(line):
            first_py_idx = idx
            first_py_line = line
            first_py_lineno = lineno
            break

    if first_py_idx is None or first_py_line is None:
        findings.append(
            Finding("launcher", "missing_python_launch", "error", rel, "tests/test.bat does not invoke Python")
        )
        return

    # Premature reward write check before Python launch
    for lineno, line in active_lines[:first_py_idx]:
        if (
            re.search(r"(?:echo|set-content|out-file|write-output|>)", line, re.I)
            and re.search(r"reward\.(?:json|txt)", line, re.I)
            and re.search(r"(?:echo\s+|:\s*|\s)[\"']?0(?:\.0+)?(?:\s|$|[}\"'>])", line, re.I)
        ):
            findings.append(
                Finding(
                    "launcher",
                    "premature_reward",
                    "error",
                    rel,
                    "Writes a placeholder 0 reward before invoking Python",
                    line=lineno,
                )
            )

    # 1. Verify isolated mode flag (-I, uppercase) on the Python invocation line
    if not re.search(r"(?:^|\s)-I(?:\s|$)", first_py_line):
        findings.append(
            Finding(
                "launcher",
                "missing_isolated_flag",
                "error",
                rel,
                "Python invocation in tests/test.bat must pass -I (isolated mode) to ignore host site/user packages",
                line=first_py_lineno,
            )
        )

    # Split before and after the Python invocation
    before_text = "\n".join(line for _, line in active_lines[:first_py_idx])
    after_text = "\n".join(line for _, line in active_lines[first_py_idx + 1 :])

    # 2. Verify pre-run cleanup of stale reward.json, score.json, status.json
    pre_deleted = _batch_deleted_targets(before_text)
    pre_missing = _covers_required_cleanups(pre_deleted)
    if pre_missing:
        findings.append(
            Finding(
                "launcher",
                "missing_pre_cleanup",
                "error",
                rel,
                f"Pre-run cleanup does not delete stale files: {', '.join(pre_missing)}",
                line=first_py_lineno,
                evidence={"missing": pre_missing, "deleted": sorted(pre_deleted)},
            )
        )

    # 3. Verify non-zero failure branch deletes stale reward/score/status and exits non-zero
    nonzero_exit, fail_body = _extract_batch_failure_branch(after_text.lower())
    if not nonzero_exit:
        findings.append(
            Finding(
                "launcher",
                "missing_fail_exit",
                "error",
                rel,
                "Missing non-zero failure exit handling after Python invocation in tests/test.bat",
            )
        )
    else:
        fail_deleted = _batch_deleted_targets(fail_body)
        fail_missing = _covers_required_cleanups(fail_deleted)
        if fail_missing:
            findings.append(
                Finding(
                    "launcher",
                    "missing_fail_cleanup",
                    "error",
                    rel,
                    f"Failure branch does not delete stale files on non-zero exit: {', '.join(fail_missing)}",
                    evidence={"missing": fail_missing, "deleted": sorted(fail_deleted)},
                )
            )


# ---------------------------------------------------------------------------
# 3. Rubric tier reachability check
# ---------------------------------------------------------------------------


def reachable_tiers(n: int) -> set[str]:
    """Return the subset of standard 5-tier levels reachable by floor(4*m/n)/4 for m in 0..n."""
    if n <= 0:
        return set()
    fmt = {0: "0", 1: "0.25", 2: "0.5", 3: "0.75", 4: "1"}
    return {fmt[(4 * m) // n] for m in range(n + 1)}


def _walk_json_nodes(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk_json_nodes(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_json_nodes(v)


def check_rubric_tiers(root: Path, findings: list[Finding]) -> set[str]:
    rubric_path = root / "tests/rubric.json"
    if not rubric_path.is_file():
        alt = root / "tests/grader/rubric.json"
        if alt.is_file():
            rubric_path = alt
        else:
            return set()
    rel = _rel_posix(rubric_path, root)
    try:
        raw = json.loads(_read_text(rubric_path))
    except ValueError as exc:
        findings.append(Finding("rubric", "invalid_rubric_json", "error", rel, f"Invalid JSON: {exc}"))
        return set()

    items = raw.get("items", raw.get("criteria")) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        findings.append(Finding("rubric", "invalid_rubric_shape", "error", rel, "Expected a list of rubric items"))
        return set()

    rows = [row for row in items if isinstance(row, dict)]
    if sum(row.get("weight") == 10 for row in rows) < 2:
        findings.append(Finding("rubric", "insufficient_core_items", "error", rel,
                                "P0: at least two positive items must weigh 10"))
    binary_ids = set()
    for row in rows:
        if row.get("type") == "binary":
            binary_ids.update(k for k in (row.get("id"), row.get("key")) if isinstance(k, str))
            if "levels" in row:
                findings.append(Finding("rubric", "invalid_binary_levels", "error", rel,
                                        f"{row.get('id')}: binary items must omit levels"))

    # Collect sibling config nodes (rubric_map.json, config.json, lines.json) for subcheck counts
    config_nodes: list[dict] = []
    for cfg_rel in (
        "tests/rubric_map.json",
        "tests/grader/rubric_map.json",
        "tests/grader/config.json",
        "tests/grader/lines.json",
    ):
        cfg_path = root / cfg_rel
        if cfg_path.is_file():
            try:
                config_nodes.extend(_walk_json_nodes(json.loads(_read_text(cfg_path))))
            except ValueError:
                pass

    for idx, row in enumerate(items, 1):
        if not isinstance(row, dict):
            continue
        item_id = str(row.get("id", f"item_{idx}"))
        if row.get("type") != "gradient":
            continue
        levels = row.get("levels")
        if not isinstance(levels, dict) or set(levels) != set(_STANDARD_TIERS) or not all(
            isinstance(v, str) and v.strip() for v in levels.values()
        ):
            findings.append(
                Finding(
                    "rubric",
                    "invalid_gradient_levels",
                    "error",
                    rel,
                    f"{item_id}: gradient item must define non-empty anchors for all five tiers ({', '.join(_STANDARD_TIERS)})",
                    evidence={"item": item_id},
                )
            )
            continue

        # Discover subcheck count(s) N from item fields, sibling configs, and tier/description text
        counts: set[int] = set()
        for data in (row, *config_nodes):
            ident = data.get("id", data.get("key"))
            for name in (item_id, row.get("key", item_id)):
                sub = data if ident == name else data.get(name)
                if isinstance(sub, dict):
                    checks = sub.get("checks", sub.get("subchecks"))
                    n_val = len(checks) if isinstance(checks, list) else sub.get("n", sub.get("check_count"))
                    if type(n_val) is int:
                        counts.add(n_val)
                elif isinstance(sub, list) and ident != name:
                    if sub and all(isinstance(x, str) for x in sub):
                        counts.add(len(sub))

        claims_by_level: dict[str, int] = {}
        for level_key, wording in [("", str(row.get("description", ""))), *levels.items()]:
            for match in re.finditer(r"(?<!\d)(\d{1,5})\s*(?:/|of\s+)(\d{1,5})(?!\d)", wording, re.I):
                before = wording[: match.start()].strip()
                after = wording[match.end() :].strip()
                if re.match(r"(?:s|sec(?:onds?)?|ms|fps|hz|m|cm|mm|km|px|degrees?)\b|[%秒米帧]", after, re.I):
                    continue
                if not (
                    (level_key and not before and (not after or after[0] in ".,，。"))
                    or re.search(r"(?:pass(?:ed|es)?|checks?|通过|子检查)\s*[:=]?$", before, re.I)
                    or re.match(r"(?:(?:\w+ )?pass(?:es|ed)?\b|(?:sub[- ]?)?checks?\b|项|个子检查|通过)", after, re.I)
                ):
                    continue
                m_val, n_val = int(match.group(1)), int(match.group(2))
                counts.add(n_val)
                if level_key:
                    claims_by_level[level_key] = m_val

            for match in re.finditer(r"(?<!\d)(\d{1,5})\s*(?:sub[- ]?checks?\b|checks?\b|[项个]子检查)", wording, re.I):
                if level_key and re.match(r"\s*(?:pass|通过)", wording[match.end() :], re.I):
                    continue
                counts.add(int(match.group(1)))

            for v in re.findall(r"(?:\bn\s*=\s*|共\s*)(\d{1,5})(?!\s*(?:/|of\b|\d))", wording, re.I):
                counts.add(int(v))

        if len(counts) > 1:
            findings.append(
                Finding(
                    "rubric",
                    "conflicting_subcheck_count",
                    "error",
                    rel,
                    f"{item_id}: conflicting subcheck counts found: {sorted(counts)}",
                    evidence={"item": item_id, "counts": sorted(counts)},
                )
            )

        for n_val in sorted(counts):
            if not 1 <= n_val <= 100_000:
                findings.append(
                    Finding(
                        "rubric",
                        "invalid_subcheck_count",
                        "error",
                        rel,
                        f"{item_id}: invalid subcheck count {n_val}",
                        evidence={"item": item_id, "n": n_val},
                    )
                )
                continue
            valid_tiers = reachable_tiers(n_val)
            claimed_counts: dict[int, str] = {}
            for level_key, desc in levels.items():
                if re.match(r"^(?:not used|unused|unreachable|n/?a|不适用|不可达|未使用)\b", desc.strip(), re.I):
                    continue
                if level_key not in valid_tiers:
                    findings.append(
                        Finding(
                            "rubric",
                            "unreachable_tier",
                            "error",
                            rel,
                            f"{item_id}: tier {level_key} is unreachable for n={n_val} subchecks "
                            f"(reachable: {sorted(valid_tiers, key=float)})",
                            evidence={"item": item_id, "n": n_val, "level": level_key, "reachable": sorted(valid_tiers, key=float)},
                        )
                    )
                m_val = claims_by_level.get(level_key)
                if m_val is None and (mm := re.match(r"(\d+)\s*(?:项|checks?\b)", desc.strip(), re.I)):
                    m_val = int(mm.group(1))
                if m_val is not None:
                    if m_val > n_val or (4 * m_val // n_val) / 4 != float(level_key) or m_val in claimed_counts:
                        findings.append(
                            Finding(
                                "rubric",
                                "tier_collision",
                                "error",
                                rel,
                                f"{item_id}: tier {level_key} claims {m_val}/{n_val} which collides or disagrees with quantization",
                                evidence={"item": item_id, "m": m_val, "n": n_val, "level": level_key},
                            )
                        )
                    claimed_counts[m_val] = level_key
    return binary_ids


# ---------------------------------------------------------------------------
# 4. Public-contract text & binary leak scanner
# ---------------------------------------------------------------------------


def _is_public_doc(rel: str) -> bool:
    return rel in ("instruction.md", "GDD.md") or rel.startswith(("environment/inputs/", "docs/"))


def _scan_png_text_chunks(path: Path) -> list[tuple[str, str, str]]:
    """Extract (chunk_type, keyword, text) from PNG tEXt, iTXt, and zTXt chunks."""
    data = path.read_bytes()
    if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return []
    out: list[tuple[str, str, str]] = []
    pos = 8
    n = len(data)
    while pos + 12 <= n:
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4 : pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > n:
            break
        payload = data[start:end]
        pos = end + 4
        if ctype == b"tEXt":
            sep = payload.find(b"\x00")
            if sep != -1:
                kw = payload[:sep].decode("latin-1", errors="replace")
                val = payload[sep + 1 :].decode("latin-1", errors="replace")
                out.append(("tEXt", kw, val))
        elif ctype == b"zTXt":
            sep = payload.find(b"\x00")
            if sep != -1 and sep + 2 <= len(payload) and payload[sep + 1] == 0:
                kw = payload[:sep].decode("latin-1", errors="replace")
                try:
                    val = zlib.decompress(payload[sep + 2 :]).decode("latin-1", errors="replace")
                    out.append(("zTXt", kw, val))
                except zlib.error:
                    pass
        elif ctype == b"iTXt":
            sep = payload.find(b"\x00")
            if sep != -1 and sep + 3 <= len(payload):
                kw = payload[:sep].decode("utf-8", errors="replace")
                comp_flag = payload[sep + 1]
                comp_method = payload[sep + 2]
                rest = payload[sep + 3 :]
                # language tag \0 translated keyword \0 text
                sep_lang = rest.find(b"\x00")
                if sep_lang != -1:
                    rest2 = rest[sep_lang + 1 :]
                    sep_trans = rest2.find(b"\x00")
                    if sep_trans != -1:
                        raw_text = rest2[sep_trans + 1 :]
                        if comp_flag == 1 and comp_method == 0:
                            try:
                                raw_text = zlib.decompress(raw_text)
                            except zlib.error:
                                raw_text = b""
                        out.append(("iTXt", kw, raw_text.decode("utf-8", errors="replace")))
        elif ctype == b"IEND":
            break
    return out


def _scan_fbx_strings(path: Path) -> list[str]:
    """Extract ASCII/UTF-8 printable string runs from ASCII or Binary FBX files."""
    data = path.read_bytes()
    # Both ASCII and binary FBX embed file paths as plain UTF-8/ASCII runs.
    # For large binary FBX files, also decompress any zlib-compressed property arrays? Paths are stored uncompressed.
    return [m.group(0).decode("utf-8", errors="replace") for m in re.finditer(rb"[\x20-\x7e]{6,512}", data)]


def check_public_leaks(root: Path, files: list[tuple[str, Path]], findings: list[Finding]) -> None:
    for rel, path in files:
        if not _is_public_doc(rel):
            continue
        suffix = path.suffix.lower()

        # Binary asset checks under environment/inputs/
        if rel.startswith("environment/inputs/") and suffix == ".png":
            for chunk_type, kw, val in _scan_png_text_chunks(path):
                if m := _BINARY_LEAK_PATH_RE.search(f"{kw} {val}"):
                    findings.append(
                        Finding(
                            "public_leak",
                            "png_metadata_leak",
                            "error",
                            rel,
                            f"PNG {chunk_type} chunk '{kw}' contains a build or personal path leak",
                            evidence={"chunk": chunk_type, "keyword": kw, "match": m.group(0)},
                        )
                    )
                    break
            continue

        if rel.startswith("environment/inputs/") and suffix == ".fbx":
            for snippet in _scan_fbx_strings(path):
                if m := _BINARY_LEAK_PATH_RE.search(snippet):
                    findings.append(
                        Finding(
                            "public_leak",
                            "fbx_path_leak",
                            "error",
                            rel,
                            "FBX file embeds a build or personal path leak",
                            evidence={"match": m.group(0)},
                        )
                    )
                    break
            continue

        if suffix not in _PUBLIC_TEXT_EXTS:
            continue

        text = _read_text(path)
        for lineno, line in enumerate(text.splitlines(), 1):
            if m := _RUBRIC_ID_RE.search(line):
                findings.append(
                    Finding(
                        "public_leak",
                        "rubric_id_leak",
                        "error",
                        rel,
                        f"Public document leaks private rubric ID '{m.group(0)}'",
                        line=lineno,
                        evidence={"match": m.group(0)},
                    )
                )
            if m := _WEIGHT_LEAK_RE.search(line):
                generic_word = bool(re.match(r"weight|权重|worth", m.group(0), re.I))
                if not generic_word or _SCORING_CONTEXT_RE.search(line):
                    findings.append(
                        Finding(
                            "public_leak",
                            "weight_leak",
                            "error",
                            rel,
                            f"Public document leaks scoring point/weight detail ('{m.group(0)}')",
                            line=lineno,
                            evidence={"match": m.group(0)},
                        )
                    )
            if m := _GRADER_FILE_RE.search(line):
                findings.append(
                    Finding(
                        "public_leak",
                        "grader_file_leak",
                        "error",
                        rel,
                        f"Public document leaks private grader file ('{m.group(0)}')",
                        line=lineno,
                        evidence={"match": m.group(0)},
                    )
                )
            if m := _PERSONAL_PATH_RE.search(line):
                findings.append(
                    Finding(
                        "public_leak",
                        "personal_path_leak",
                        "error",
                        rel,
                        "Public document contains a personal home path",
                        line=lineno,
                        evidence={"match": m.group(0)},
                    )
                )


# ---------------------------------------------------------------------------
# 5. Single-version evidence & packaging reconciliation
# ---------------------------------------------------------------------------


def _check_task_toml(root: Path, files: list[tuple[str, Path]], findings: list[Finding]) -> dict:
    toml_path = root / "task.toml"
    if not toml_path.is_file():
        findings.append(Finding("packaging", "missing_task_toml", "error", "task.toml", "Missing task.toml"))
        return {}
    try:
        data = tomllib.loads(_read_text(toml_path))
    except tomllib.TOMLDecodeError as exc:
        findings.append(
            Finding("packaging", "invalid_task_toml", "error", "task.toml", f"Invalid task.toml syntax: {exc}")
        )
        return {}

    if not isinstance(data.get("version"), str) or not data["version"].strip():
        findings.append(Finding("packaging", "invalid_task_toml", "error", "task.toml", "Missing top-level version"))

    meta = data.get("metadata")
    if not isinstance(meta, dict):
        findings.append(Finding("packaging", "missing_metadata", "error", "task.toml", "Missing [metadata] table"))
        return data

    try:
        buyer_environment(data)
        check_projects(files, meta["ue_version"], None)
        for rel, path in files:
            check_environment_file(rel, path)
    except ValueError as exc:
        findings.append(Finding("packaging", "unsupported_runner", "error", "task.toml", str(exc)))

    for key in _REQUIRED_TOML_META:
        val = meta.get(key)
        if val is None:
            findings.append(
                Finding("packaging", "missing_metadata", "error", "task.toml", f"Missing metadata.{key}")
            )
            continue
        if key == "expert_time_minutes":
            if not _is_number(val) or val <= 0:
                findings.append(
                    Finding(
                        "packaging",
                        "invalid_metadata",
                        "error",
                        "task.toml",
                        "metadata.expert_time_minutes must be a positive number",
                    )
                )
        else:
            if not isinstance(val, str) or val.strip().lower() in _PLACEHOLDER_VALUES:
                findings.append(
                    Finding(
                        "packaging",
                        "invalid_metadata",
                        "error",
                        "task.toml",
                        f"metadata.{key} is empty or still has a placeholder value",
                    )
                )

    task_version = meta.get("task_version")
    if isinstance(task_version, str) and not re.fullmatch(r"\d+\.\d+\.\d+", task_version.strip()):
        findings.append(
            Finding(
                "packaging",
                "invalid_task_version",
                "error",
                "task.toml",
                f"metadata.task_version '{task_version}' must be semantic version X.Y.Z",
            )
        )

    for section in ("agent", "verifier"):
        sec = data.get(section)
        if not isinstance(sec, dict) or not _is_number(sec.get("timeout_sec")) or sec["timeout_sec"] <= 0:
            findings.append(
                Finding(
                    "packaging",
                    "invalid_timeout",
                    "error",
                    "task.toml",
                    f"[{section}].timeout_sec must be a positive number",
                )
            )

    starter = meta.get("starter_project")
    file_set = {rel for rel, _ in files}
    if starter is not None or meta.get("development_type") == "T3":
        if (
            not isinstance(starter, str)
            or not starter.startswith("environment/inputs/")
            or not starter.lower().endswith(".uproject")
            or "\\" in starter
            or ".." in Path(starter).parts
            or starter not in file_set
        ):
            findings.append(
                Finding(
                    "packaging",
                    "invalid_starter_project",
                    "error",
                    "task.toml",
                    "metadata.starter_project must point to an existing .uproject under environment/inputs/",
                    evidence={"starter_project": starter},
                )
            )

    return data


def _check_sha256sums(root: Path, findings: list[Finding]) -> None:
    for rel in ("SHA256SUMS", "evidence/SHA256SUMS"):
        sums_path = root / rel
        if not sums_path.is_file():
            continue
        base_dir = sums_path.parent
        lines = _read_text(sums_path).splitlines()
        for lineno, raw in enumerate(lines, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
            if not match:
                findings.append(
                    Finding(
                        "packaging",
                        "sha256sums_format",
                        "error",
                        rel,
                        f"Malformed SHA256SUMS line {lineno}",
                        line=lineno,
                    )
                )
                continue
            expected_hex = match.group(1).lower()
            target_rel = match.group(2).strip().replace("\\", "/")
            target_path = (base_dir / target_rel).resolve()
            if target_rel.startswith("/") or ".." in Path(target_rel).parts or not target_path.is_relative_to(root.resolve()):
                findings.append(
                    Finding(
                        "packaging",
                        "sha256sums_path",
                        "error",
                        rel,
                        f"Unsafe path in SHA256SUMS: {target_rel}",
                        line=lineno,
                    )
                )
                continue
            if not target_path.is_file():
                findings.append(
                    Finding(
                        "packaging",
                        "sha256sums_missing",
                        "error",
                        rel,
                        f"Listed file is missing: {target_rel}",
                        line=lineno,
                        evidence={"target": target_rel},
                    )
                )
                continue
            actual_hex = hashlib.sha256(target_path.read_bytes()).hexdigest()
            if actual_hex != expected_hex:
                findings.append(
                    Finding(
                        "packaging",
                        "sha256sums_mismatch",
                        "error",
                        rel,
                        f"SHA-256 mismatch for {target_rel}",
                        line=lineno,
                        evidence={"target": target_rel, "expected": expected_hex, "actual": actual_hex},
                    )
                )


def _scores_agree(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 or a == round(b, 4) or b == round(a, 4)


def _check_item_levels(score: dict, rel: str, binary_ids: set[str], findings: list[Finding]) -> None:
    def check(key, value):
        allowed = (0, 1) if key in binary_ids else (0, 0.25, 0.5, 0.75, 1)
        if type(value) not in (int, float) or value not in allowed:
            findings.append(Finding("rubric", "invalid_item_level", "error", rel,
                                    f"P0: {key} awarded {value!r}, expected one of {allowed}"))

    items = score.get("items")
    if isinstance(items, list):
        for row in items:
            if isinstance(row, dict) and isinstance(row.get("id"), str) and "level" in row:
                check(row["id"], row["level"])
    levels = score.get("levels")
    if isinstance(levels, dict):
        for key, value in levels.items():
            check(key, value)
        deductions = score.get("deduction_evidence")
        if isinstance(deductions, dict):
            for key, entry in deductions.items():
                if isinstance(entry, dict) and "level" in entry:
                    check(key, entry["level"])


def _check_evidence_agreement(
    root: Path, files: list[tuple[str, Path]], toml_data: dict, findings: list[Finding], binary_ids: set[str]
) -> None:
    meta = toml_data.get("metadata") if isinstance(toml_data.get("metadata"), dict) else {}
    expected_task_id = meta.get("task_id")
    expected_version = meta.get("task_version")

    # Group evidence directories containing reward.json / score.json / summary.json / status.json
    by_dir: dict[str, dict[str, Path]] = {}
    evidence_names = {"reward.json", "score.json", "summary.json", "status.json", "reward.txt"}
    for rel, path in files:
        if not rel.startswith("evidence/"):
            continue
        folder, _, name = rel.rpartition("/")
        low_name = name.lower()
        if low_name in evidence_names or low_name == "quick.json" or (
            low_name.startswith(("rescore-", "partial-rescore-")) and low_name.endswith(".json")
        ):
            by_dir.setdefault(folder, {})[low_name] = path

    for folder, group in sorted(by_dir.items()):
        parsed: dict[str, dict] = {}
        raw_bytes: dict[str, bytes] = {}
        for name, path in sorted(group.items()):
            raw = path.read_bytes()
            raw_bytes[name] = raw
            rel = _rel_posix(path, root)
            if name == "reward.txt":
                try:
                    val = float(raw.decode("utf-8-sig").strip())
                    if not math.isfinite(val):
                        raise ValueError("non-finite")
                    parsed[name] = {"reward": val}
                except ValueError:
                    findings.append(
                        Finding("packaging", "evidence_invalid_json", "error", rel, "reward.txt is not a finite number")
                    )
                continue
            try:
                obj = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(obj, dict):
                    raise ValueError("expected JSON object")
                if name == "score.json" or name not in evidence_names:
                    _check_item_levels(obj, rel, binary_ids, findings)
                if name in evidence_names:
                    parsed[name] = obj
            except ValueError as exc:
                findings.append(
                    Finding("packaging", "evidence_invalid_json", "error", rel, f"Invalid JSON in {name}: {exc}")
                )

        # Check status.json terminal health
        if "status.json" in parsed:
            st = parsed["status.json"]
            status_val = str(st.get("status", "")).lower()
            if st.get("unfinished_stages") or status_val in ("failed", "deadline", "error", "pending"):
                findings.append(
                    Finding(
                        "packaging",
                        "evidence_incomplete_status",
                        "error",
                        f"{folder}/status.json",
                        f"status.json indicates incomplete or failed run (status={status_val!r})",
                    )
                )

        # Collect numeric reward/score values across reward.json, score.json, summary.json, reward.txt
        observed_scores: list[tuple[str, float]] = []
        for name in ("reward.json", "score.json", "summary.json", "reward.txt"):
            if name not in parsed:
                continue
            obj = parsed[name]
            for key in ("reward", "score"):
                if key in obj:
                    if not _is_number(obj[key]):
                        findings.append(
                            Finding(
                                "packaging",
                                "evidence_mismatch",
                                "error",
                                f"{folder}/{name}",
                                f"Field '{key}' must be a finite number",
                            )
                        )
                    else:
                        observed_scores.append((f"{name}.{key}", float(obj[key])))

        if len(observed_scores) >= 2:
            ref_label, ref_val = observed_scores[0]
            for label, val in observed_scores[1:]:
                if not _scores_agree(ref_val, val):
                    findings.append(
                        Finding(
                            "packaging",
                            "evidence_mismatch",
                            "error",
                            folder,
                            f"Score mismatch between {ref_label} ({ref_val}) and {label} ({val})",
                            evidence={"scores": dict(observed_scores)},
                        )
                    )
                    break

        # Cross-check task_id / task_version / grader_version against each other and task.toml
        versions_seen: list[tuple[str, str]] = []
        ids_seen: list[tuple[str, str]] = []
        for name, obj in sorted(parsed.items()):
            for k in ("task_version", "grader_version"):
                if k in obj and isinstance(obj[k], str):
                    versions_seen.append((f"{name}.{k}", obj[k]))
            if "task_id" in obj and isinstance(obj["task_id"], str):
                ids_seen.append((f"{name}.task_id", obj["task_id"]))

        if expected_version and isinstance(expected_version, str):
            for label, ver in versions_seen:
                if ver != expected_version:
                    findings.append(
                        Finding(
                            "packaging",
                            "evidence_version_mismatch",
                            "error",
                            f"{folder}/{label.split('.', 1)[0]}",
                            f"{label}='{ver}' disagrees with task.toml task_version='{expected_version}'",
                        )
                    )
        if expected_task_id and isinstance(expected_task_id, str):
            for label, tid in ids_seen:
                if tid != expected_task_id:
                    findings.append(
                        Finding(
                            "packaging",
                            "evidence_task_id_mismatch",
                            "error",
                            f"{folder}/{label.split('.', 1)[0]}",
                            f"{label}='{tid}' disagrees with task.toml task_id='{expected_task_id}'",
                        )
                    )

        # Cross-check summary.json fields against score.json
        if "summary.json" in parsed and "score.json" in parsed:
            summary = parsed["summary.json"]
            score_obj = parsed["score.json"]
            for key in ("points", "maximum"):
                if key in summary and key in score_obj:
                    if not (_is_number(summary[key]) and _is_number(score_obj[key]) and _scores_agree(summary[key], score_obj[key])):
                        findings.append(
                            Finding(
                                "packaging",
                                "evidence_mismatch",
                                "error",
                                f"{folder}/summary.json",
                                f"summary.json '{key}' ({summary[key]}) disagrees with score.json ({score_obj[key]})",
                            )
                        )
            if "score_file_sha256" in summary:
                actual_sha = hashlib.sha256(raw_bytes["score.json"]).hexdigest()
                if summary["score_file_sha256"] != actual_sha:
                    findings.append(
                        Finding(
                            "packaging",
                            "evidence_mismatch",
                            "error",
                            f"{folder}/summary.json",
                            "summary.json score_file_sha256 does not match score.json",
                            evidence={"expected": summary["score_file_sha256"], "actual": actual_sha},
                        )
                    )


def _check_answer_versions(root: Path, files: list[tuple[str, Path]], findings: list[Finding]) -> None:
    versions: set[str] = set()
    instruction_hashes: set[str] = set()
    reported_retired = False

    def inspect_token(token: str, source_rel: str) -> None:
        nonlocal reported_retired
        norm = unquote(token).replace("\\", "/").lower()
        if _RETIRED_DIR_RE.search(norm):
            leaf = re.split(r"[?#]", norm, maxsplit=1)[0].rsplit("/", 1)[-1]
            if not reported_retired and (_OUTPUT_ARTIFACT_RE.fullmatch(leaf) or _ANSWER_NAMED_RE.search(norm)):
                reported_retired = True
                findings.append(
                    Finding(
                        "packaging",
                        "archived_evidence",
                        "error",
                        source_rel,
                        f"Retired or archived answer/result path found: '{token}'",
                    )
                )
        if _ANSWER_NAMED_RE.search(norm):
            for m in _ANSWER_VERSIONED_RE.finditer(norm):
                ver = (m.group(1) or m.group(2)).removeprefix("v")
                versions.add(ver)

    for rel, path in files:
        inspect_token(rel, rel)
        suffix = path.suffix.lower()
        if rel.startswith("evidence/") and suffix in (".json", ".jsonl"):
            try:
                text = _read_text(path)
                lines = text.splitlines() if suffix == ".jsonl" else [text]
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    for node in _walk_json_nodes(obj):
                        av = node.get("answer_version")
                        if isinstance(av, str) and re.fullmatch(_VERSION_TOKEN, av.strip().lower()):
                            versions.add(av.strip().lower().removeprefix("v"))
                        ih = node.get("instruction_sha256")
                        if isinstance(ih, str) and ih.strip():
                            instruction_hashes.add(ih.strip().lower())
            except ValueError:
                pass
        elif rel.startswith("evidence/") and suffix in (".md", ".txt"):
            for tok in re.findall(r"""[^\s'"\x60()<>{},\[\]]+""", _read_text(path)):
                inspect_token(tok, rel)

    if len(versions) > 1:
        findings.append(
            Finding(
                "packaging",
                "duplicate_answer_version",
                "error",
                "evidence",
                f"Multiple competing answer versions detected: {sorted(versions)}",
                evidence={"versions": sorted(versions)},
            )
        )
    if len(instruction_hashes) > 1:
        findings.append(
            Finding(
                "packaging",
                "duplicate_answer_version",
                "error",
                "evidence",
                "Conflicting instruction_sha256 digests found across evidence files",
                evidence={"digests": sorted(instruction_hashes)},
            )
        )


def _check_videos(root: Path, files: list[tuple[str, Path]], findings: list[Finding]) -> None:
    videos = [(rel, path) for rel, path in files if rel.startswith("evidence/") and path.suffix.lower() in _VIDEO_EXTS]
    if not videos:
        return

    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        findings.append(
            Finding(
                "packaging",
                "video_unchecked",
                "info",
                videos[0][0],
                "ffprobe is not installed; skipping gameplay video duration and resolution checks",
                evidence={"videos": [rel for rel, _ in videos]},
            )
        )
        return

    for rel, path in videos:
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "format=duration:stream=width,height",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode != 0:
                raise ValueError(proc.stderr.strip() or f"ffprobe exited {proc.returncode}")
            info = json.loads(proc.stdout)
            streams = info.get("streams") or []
            if not streams:
                raise ValueError("no video stream found")
            width = int(streams[0]["width"])
            height = int(streams[0]["height"])
            duration = float(info["format"]["duration"])
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as exc:
            findings.append(
                Finding(
                    "packaging",
                    "video_spec_violation",
                    "error",
                    rel,
                    f"Unable to probe gameplay video: {exc}",
                )
            )
            continue

        problems = []
        if not math.isfinite(duration) or duration < _MIN_VIDEO_DURATION_S:
            problems.append(f"duration {duration:.1f}s < {_MIN_VIDEO_DURATION_S:.0f}s")
        if not (0 < width <= _MAX_VIDEO_WIDTH and 0 < height <= _MAX_VIDEO_HEIGHT):
            problems.append(f"resolution {width}x{height} exceeds {_MAX_VIDEO_WIDTH}x{_MAX_VIDEO_HEIGHT}")
        if problems:
            findings.append(
                Finding(
                    "packaging",
                    "video_spec_violation",
                    "error",
                    rel,
                    "Gameplay video violates packaging spec: " + "; ".join(problems),
                    evidence={"duration_s": duration, "width": width, "height": height},
                )
            )


# ---------------------------------------------------------------------------
# Public API & CLI
# ---------------------------------------------------------------------------


def audit_package(package_dir: str | Path, *, check_video: bool = True) -> dict[str, object]:
    """Run all pre-submission static and packaging checks on a task package directory."""
    root = Path(package_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Package directory not found: {package_dir}")

    findings: list[Finding] = []
    checks_run = ["grader_ast", "launcher", "rubric", "public_leak", "packaging"]

    def inspect(check, *args, default=None):
        try:
            return check(root, *args)
        except (OSError, ValueError, TypeError, LookupError, AttributeError, RecursionError, ArithmeticError) as exc:
            path = getattr(exc, "filename", None)
            rel = _rel_posix(Path(path), root) if path and Path(path).is_relative_to(root) else check.__name__
            if not any(f.path == rel and f.code == "unreadable_file" for f in findings):
                findings.append(Finding("packaging", "unreadable_file", "error", rel,
                                        f"Incomplete {check.__name__}: {exc}"))
            return default

    files = []
    try:
        files.extend(_iter_package_files(root))
    except OSError as exc:
        findings.append(Finding("packaging", "unreadable_file", "error", ".", f"Incomplete inventory: {exc}"))

    inspect(check_grader_ast, files, findings)
    inspect(check_launcher, findings)
    binary_ids = inspect(check_rubric_tiers, findings, default=set())
    inspect(check_public_leaks, files, findings)
    toml_data = inspect(_check_task_toml, files, findings, default={})
    inspect(_check_sha256sums, findings)
    inspect(_check_evidence_agreement, files, toml_data, findings, binary_ids)
    inspect(_check_answer_versions, files, findings)
    if check_video:
        inspect(_check_videos, files, findings)

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    infos = sum(1 for f in findings if f.severity == "info")
    return {
        "package": str(root),
        "ok": errors == 0,
        "verdict": "PASS" if errors == 0 else "FAIL",
        "summary": {
            "errors": errors,
            "warnings": warnings,
            "info": infos,
            "checks_run": checks_run,
        },
        "findings": [f.to_dict() for f in findings],
    }


def format_human(report: dict[str, object]) -> str:
    lines = [f"Package audit: {report['verdict']} ({report['package']})"]
    summary = report["summary"]
    lines.append(
        f"Summary: {summary['errors']} error(s), {summary['warnings']} warning(s), {summary['info']} info"
    )
    for item in report["findings"]:
        loc = f"{item['path']}:{item['line']}" if "line" in item else str(item["path"])
        lines.append(
            f"  [{str(item['severity']).upper()}] {item['category']}/{item['code']} {loc} - {item['message']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-submission static and packaging audit for game task packages.")
    parser.add_argument("package_dir", type=Path, help="Path to the task package directory")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON report")
    parser.add_argument("--skip-video", action="store_true", help="Skip ffprobe gameplay video checks")
    args = parser.parse_args(argv)
    try:
        report = audit_package(args.package_dir, check_video=not args.skip_video)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"Audit error: {exc}\n")
        return 2
    if args.as_json:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(format_human(report) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
