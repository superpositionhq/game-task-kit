"""The shared part of the checker: build, play, save, score. Don't change this file; write checks.py.

  grade.py                      grade C:\\workspace\\exports\\project (what test.bat does)
  grade.py --quick              only the plays marked "quick" in checks.py: an estimate in quick.json, never a reward
  grade.py --rescore <folder>   score the plays saved in <folder> again, without building or playing
                                (with --quick: from its quick plays only, to compare with another quick check)
  grade.py --rescore <folder> --only ID [ID ...]
                                re-run only the named rubric items on saved plays (diagnostic; no full score)
  grade.py --update <folder>    make only the plays that are new or changed since <folder> was saved, then score it
  grade.py --stamp <folder>     note which game and inputs a saved result or model run is made from (run it from the
                                package folder, before the model run or when the result is saved)
  grade.py --status <task folder>   what is out of date in results\\ and runs\\, and the least that has to be redone
  grade.py --baseline <folder>  from the untouched start's saved plays: refuse if any item pays or charges it
  grade.py --check-coverage ID [ID ...]   match pilot IDs to callable checks before weights exist
  grade.py --check-rubric       validate rubric.json and exact check coverage
  grade.py --same-as <folder>   name every file that differs from another copy of the package (evidence is left out)
  grade.py --check-assets       find assets the package uses but doesn't hold, and supplied ones that aren't listed
  grade.py --check-text         check public documents for evaluation disclosures (from the package folder)

Exit 0: a score was written or Stage C settlement is pending. Exit 2: the PC, Unreal or this checker failed; there is no score.
"""
import argparse
import functools
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent
SHARED = HERE / "shared"
for piece in ("win_engine", "win_game_exit", "win_tesseract"):
    sys.path.insert(0, str(SHARED / piece))
sys.path.insert(0, str(HERE))
from desktop_guard import INTERRUPTED, NO_PRECACHE, NO_UDP, Interrupted
import job_slots
import visual_judge
import sol_client
import score_inputs
import winbox

PROJECT = Path(r"C:\workspace\exports\project")
REWARD = Path(os.environ.get("VERIFIER_LOGS", r"C:\logs\verifier")) / "reward.json"
ARTIFACTS = Path(os.environ.get("GRADER_ARTIFACTS", r"C:\logs\artifacts"))
BUILT = {"Binaries", "Intermediate", "Saved", "DerivedDataCache", ".git", ".vs"}

DEFAULT_LIMIT_S = 300 * 60
TEARDOWN_RESERVE_S = 600
CANDIDATE_CRASH_EXIT = 42
STAGES = ("package", "plays", "score")


def resolve_time_limit(env=None, grader_dir=None, task_root=None, reserve_s=TEARDOWN_RESERVE_S):
    """Resolve total check budget in seconds from GRADER_LIMIT_S -> verifier_limit.json -> task.toml -> fallback,
    minus teardown reserve."""
    env = os.environ if env is None else env
    grader_dir = Path(grader_dir) if grader_dir is not None else HERE
    task_root = Path(task_root) if task_root is not None else TESTS.parent
    raw_limit, source = None, "default"
    raw_env = (env.get("GRADER_LIMIT_S") or "").strip()
    if raw_env:
        try:
            val = float(raw_env)
            if math.isfinite(val) and val > 0:
                raw_limit, source = val, "GRADER_LIMIT_S"
        except ValueError:
            pass
    if raw_limit is None:
        limit_json = grader_dir / "verifier_limit.json"
        if limit_json.is_file():
            try:
                data = json.loads(limit_json.read_text(encoding="utf-8-sig"))
                val = float(data["timeout_sec"])
                if math.isfinite(val) and val > 0:
                    raw_limit, source = val, "verifier_limit.json"
            except (OSError, ValueError, KeyError, TypeError):
                pass
    if raw_limit is None:
        task_toml = task_root / "task.toml"
        if task_toml.is_file():
            try:
                import tomllib
                data = tomllib.loads(task_toml.read_text(encoding="utf-8-sig"))
                val = float(data["verifier"]["timeout_sec"])
                if math.isfinite(val) and val > 0:
                    raw_limit, source = val, "task.toml"
            except (OSError, ValueError, KeyError, TypeError):
                pass
    if raw_limit is None:
        raw_limit = float(DEFAULT_LIMIT_S)
    effective_reserve = float(reserve_s) if raw_limit > reserve_s else 0.0
    return max(1.0, raw_limit - effective_reserve), source


_DEFAULT_TIME_LIMIT = resolve_time_limit()[0]
TIME_LIMIT = _DEFAULT_TIME_LIMIT
CLOCK = {"ends": None, "step": "starting", "started": None, "limit": None, "done_stages": set()}

WEIGHTS = {10, 7, 3, -3, -7, -10}
LEVELS = {0, 0.25, 0.5, 0.75, 1}
LEVEL_KEYS = {"1", "0.75", "0.5", "0.25", "0"}
DIMENSIONS = {"完整性", "可玩性", "需求对齐", "美观度与表现质量", "游戏设计与体验", "工程与运行质量"}


class CheckerError(Exception):
    """The PC, Unreal or the checker failed. Never a score."""


class DeadlineError(CheckerError):
    """The check reached its configured time budget before completion."""


def effective_time_limit():
    if TIME_LIMIT != _DEFAULT_TIME_LIMIT:
        return float(TIME_LIMIT), "override"
    return resolve_time_limit()


def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)
    CLOCK["step"] = text


def time_left():
    """Seconds left for this check. Running out is never a score."""
    if CLOCK["ends"] is None:
        return float("inf")
    left = CLOCK["ends"] - time.monotonic()
    if left <= 0:
        limit = CLOCK["limit"] or effective_time_limit()[0]
        raise DeadlineError(f"the check ran out of time ({limit / 60:.0f} minutes); the last step was: {CLOCK['step']}")
    return left


def write_status(state, unfinished_stages=(), reason=None):
    """Write structured status.json beside reward.json."""
    REWARD.parent.mkdir(parents=True, exist_ok=True)
    started = CLOCK.get("started")
    elapsed = round(max(0.0, time.monotonic() - started), 2) if started is not None else 0.0
    payload = {
        "status": state,
        "elapsed_s": elapsed,
        "unfinished_stages": list(unfinished_stages),
    }
    if reason:
        payload["reason"] = reason
    (REWARD.parent / "status.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return payload


# --- the rubric -------------------------------------------------------------------------------------------------------

def rubric_faults(items):
    """What the rubric specification would refuse in rubric.json."""
    out = []
    for n, item in enumerate(items, 1):
        name = item.get("id", f"item {n}")
        if item.get("id") != f"R{n:02d}":
            out.append(f"{name}: ids run R01, R02, ... in order (expected R{n:02d})")
        if not str(item.get("description", "")).strip() or "FILL" in json.dumps(item, ensure_ascii=False):
            out.append(f"{name}: not filled in")
        if item.get("dimension") not in DIMENSIONS:
            out.append(f"{name}: dimension must be one of {sorted(DIMENSIONS)}")
        if item.get("criterion_type") not in ("Objective", "Subjective"):
            out.append(f"{name}: criterion_type is Objective or Subjective")
        if item.get("criterion_necessity") not in ("Explicit", "Implicit"):
            out.append(f"{name}: criterion_necessity is Explicit or Implicit")
        if item.get("weight") not in WEIGHTS:
            out.append(f"{name}: weight {item.get('weight')} is not one of 10, 7, 3, -3, -7, -10")
        if item.get("type") == "gradient":
            levels = item.get("levels") or {}
            if set(levels) != LEVEL_KEYS or not all(str(v).strip() for v in levels.values()):
                out.append(f"{name}: a gradient item describes exactly the levels 1, 0.75, 0.5, 0.25 and 0")
        elif item.get("type") == "binary":
            if "levels" in item:
                out.append(f"{name}: a binary item has no levels")
        else:
            out.append(f"{name}: type is binary or gradient")
    weights = [i["weight"] for i in items if i.get("weight") in WEIGHTS]
    plus, minus = sum(w for w in weights if w > 0), -sum(w for w in weights if w < 0)
    if weights.count(10) < 2:
        out.append("at least two items must weigh 10")
    if not minus:
        out.append("at least one item must be a deduction")
    if minus * 2 >= plus:
        out.append(f"deductions ({minus}) must be less than half of the points ({plus})")
    return out


def judge_budget(items):
    try:
        selection = HERE / "sol_items.json"
        try:
            ids, summary = visual_judge.budget(items, selection)
        except FileNotFoundError:
            if selection.is_symlink() or selection.exists():
                raise
            positive = sum(max(0, item["weight"]) for item in items)
            if positive <= 0:
                raise ValueError("no positive points")
            ids, summary = set(), f"LLM judge weight 0/{positive} positive points (no Sol selection)"
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise CheckerError(f"Sol budget: {exc}") from None
    say(summary)
    return ids


def load_rubric():
    items = json.loads((TESTS / "rubric.json").read_text(encoding="utf-8"))
    faults = rubric_faults(items)
    if faults:
        raise CheckerError("rubric.json: " + "; ".join(faults))
    judge_budget(items)
    return items


def total(items, levels):
    """Normalized reward formula: max(0, (points earned - deductions) / all positive points)."""
    plus = sum(i["weight"] for i in items if i["weight"] > 0)
    return round(max(0.0, sum(i["weight"] * levels[i["id"]] for i in items) / plus), 4)


# --- what the model is told -------------------------------------------------------------------------------------------

UNIT = r"(%|percent|mm|cm|centimet\w+|m|met(er|re)s?|units?|uu|degrees?|°|pixels?|px|frames?|ms|milliseconds?|s|seconds?)(?![\w])"
AMOUNT = r"(\d[\d.,]*|half|an?|one|two|three|four|five|ten)( an?)?[ -]?"
TELLS = re.compile(r"toleranc|pass[- ]marks?\b|margins? of error|error margin", re.I)
# Match evaluation context. Ordinary gameplay points, rewards and time limits are legitimate.
DISCLOSURE = re.compile(
    r"\b(?:RL|reinforcement[- ]learning|AI|LLM|model|agent|coding)[- ]+(?:benchmark|evaluation task)\b"
    r"|\b(?:RL|reinforcement[- ]learning) task\b|\b(?:hidden|secret|private|held[- ]out) (?:tests?|probes?|grader|verifier|rubric)\b"
    r"|\b(?:this|the) (?:is (?:an? )?)?benchmark (?:task|evaluates|tests|measures)\b"
    r"|\b(?:your (?:work|solution|submission|implementation)|submissions?) (?:will be|is|are) (?:graded|evaluated|scored)\b"
    r"|\b(?:grading|evaluation|scoring) (?:rubric|harness|criteria|weights?)\b"
    r"|\b(?:automated|automatic|external|our|the) (?:grader|verifier)\b"
    r"|\b(?:LLM|AI|model)[- ]+(?:as[- ]+(?:a[- ]+)?)?judge\b"
    r"|\b(?:reward\.json|rubric\.json|grade\.py|tests[/\\]grader)\b"
    r"|\b(?:starting project|starter|submission|project) (?:unchanged )?(?:scores?|earns?|gets?) (?:0|zero|no credit)\b"
    r"|\ba run (?:that [^.!?]{1,60} )?is void\b|\bhow (?:the|your) (?:game|work|submission) (?:is|will be) (?:checked|graded|scored)\b",
    re.I)
REVIEW = re.compile(r"\b(?:benchmark|rubric|verifier|grader|test harness|test seeds?|evaluation|pass threshold|"
                    r"partial credit|full credit|evaluated|graded|deductions?|judge prompt)\b", re.I)
MIGHT_TELL = re.compile(r"±|\+/-|plus or minus|give or take|\b(differ|vary|deviate|be off|be out) by (up to|at most|no more "
                        r"than|less than) |\b(within|to within|at least|at most|no more than|no less than|less than|more than|under|over|up to|"
                        r"closer than|accurate to)( about)? " + AMOUNT + UNIT, re.I)


DOCUMENTS = {".md", ".txt", ".docx", ".html", ".htm", ".rtf", ".csv", ".json", ".yaml", ".yml"}
CANT_READ = {".pdf", ".doc", ".odt", ".pptx", ".xlsx"}


def words(path):
    """A document's text. Word files are zips; their paragraphs become lines."""
    if path.suffix.lower() != ".docx":
        return path.read_text(encoding="utf-8-sig", errors="replace")
    with zipfile.ZipFile(path) as z:
        return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", z.read("word/document.xml").decode("utf-8"))))


def told(root):
    """Where any document the model gets says how it is marked: (certain, possible, documents this can't read).

    Inspect public documents and flag possible leaks in source and settings for manual review.
    Third-party plugin documents are advisory so legitimate engine terminology stays usable."""
    inputs, certain, possible, unread = root / "environment" / "inputs", [], [], []
    for p in [root / "instruction.md"] + sorted(inputs.rglob("*")):
        rel, kind = p.relative_to(root), p.suffix.lower()
        in_game = "starter" in rel.parts
        review_only = kind in {".cpp", ".h", ".hpp", ".inl", ".cs", ".ini", ".py", ".ps1", ".bat", ".toml"} or (
            in_game and kind in {".csv", ".json", ".yaml", ".yml"})
        if not p.is_file() or BUILT & set(rel.parts):
            continue
        if kind in CANT_READ:
            unread.append(rel.as_posix())
        if kind not in DOCUMENTS and not review_only:
            continue
        try:
            raw = words(p)
        except (zipfile.BadZipFile, KeyError, OSError):
            unread.append(rel.as_posix())
            continue
        text = re.sub(r"\s", " ", raw)  # the same length, so places match; a sentence can run over two lines
        target = possible if "Plugins" in rel.parts else certain
        patterns = [(DISCLOSURE, possible if review_only else target), (REVIEW, possible)]
        if not review_only:
            patterns.extend([(TELLS, target), (MIGHT_TELL, possible)])
        for pattern, into in patterns:
            for m in pattern.finditer(text):
                around = text[max(0, m.start() - 60):m.end() + 40].strip()
                into.append(f'{rel.as_posix()}, line {raw.count(chr(10), 0, m.start()) + 1}: "...{around}..."')
    return certain, possible, unread


def check_text(root):
    if not (root / "instruction.md").is_file():
        raise CheckerError("run this from the package folder's tests\\grader, not from C:\\tests")
    certain, possible, unread = told(root)
    if unread:
        say("This can't open these, so read them yourself, or turn them into .md files:\n  " + "\n  ".join(unread))
    if possible:
        say("Review these lines for leaked evaluation details. Keep genuine gameplay rules and interface requirements:\n  " + "\n  ".join(possible))
    if certain:
        print("\nSTOPPED: the model would be told how its work is marked.\n\nWhere:\n  " + "\n  ".join(certain) +
              "\n\nWhy it matters: the developer can see private evaluation details."
              "\nWhat to do: move those details into private notes. Keep gameplay and delivery requirements "
              "in the brief. Review the flagged lines and rerun the text check."
              "\nTell the maker which files and lines needed correction and why.\n", flush=True)
        return 2
    say("no blocking evaluation disclosures found" + (", apart from what is listed above" if possible or unread else ""))
    return 0


# --- the assets that go with the task ---------------------------------------------------------------------------------

NAMED = re.compile(rb"(?s)(?=(.{4})(/[A-Za-z_]\w*(?:/[\w\-+. ]+)+)\0)")  # how Unreal stores a name: its length, then the text
LFS = b"version https://git-lfs.github.com/spec/"


def plugin_place(name, project, engine):
    """Where a plugin is: "project", "engine", "added" (installed into the engine from a store) or None."""
    if any(p.stem.lower() == name for p in (project / "Plugins").rglob("*.uplugin")):
        return "project"
    found = [p for p in (Path(engine) / "Engine" / "Plugins").rglob("*.uplugin") if p.stem.lower() == name] if engine else []
    if not found:
        return None
    return "added" if all("Marketplace" in p.parts for p in found) else "engine"


def asset_faults(project, engine=None):
    """What a project uses but doesn't have inside it."""
    content, missing, outside, out = project / "Content", {}, {}, []
    if not any(project.glob("*.uproject")):
        return []
    files = [p for p in sorted(content.rglob("*")) if p.suffix.lower() in (".uasset", ".umap")]
    have = {"/game/" + p.relative_to(content).with_suffix("").as_posix().lower() for p in files}
    have |= {re.sub(r"_\d+$", "", name) for name in have}  # Unreal keeps the number at the end of a name apart
    for p in files:
        data = p.read_bytes()
        if data.startswith(LFS):
            out.append(f"{p.relative_to(project).as_posix()} is a Git LFS pointer, not the file")
            continue
        for size, name in set(NAMED.findall(data)):
            if int.from_bytes(size, "little") != len(name) + 1:
                continue
            name = name.decode().lower().split(".")[0]
            root = name.split("/")[1]
            if root in ("engine", "script", "temp", "memory"):
                continue
            if root != "game":
                outside.setdefault(root, p.name)
            elif name not in have:
                missing.setdefault(name, p.name)
    out += [f"{name} is missing; {user} uses it" for name, user in sorted(missing.items())]
    for name, user in sorted(outside.items()):
        place = plugin_place(name, project, engine)
        if place == "added":
            out.append(f"the plugin {name} was installed into Unreal from a store, so nobody else has it; {user} uses it")
        elif place is None and engine:
            out.append(f"the plugin {name} is not in the project or in Unreal; {user} uses it")
    return out


def same_as(root, other):
    """Whether two copies of the package hold the same files. Evidence may differ: it is added after the checks."""
    def files(folder):
        return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.relative_to(folder).parts[0] != "evidence"}
    if not (other / "tests" / "rubric.json").is_file():
        raise CheckerError(f"{other} is not a package folder")
    ours, theirs = files(root), files(other)
    changed = sorted(f for f in ours.keys() | theirs.keys() if ours.get(f) != theirs.get(f))
    if changed:
        print(f"\nNOT THE SAME: {len(changed)} files differ from the copy that was checked:\n  " + "\n  ".join(changed[:40]) +
              "\nRedo only what --status says they touch.\n", flush=True)
        return 2
    say(f"the same {len(ours)} files as the copy that was checked")
    return 0


def check_t3_images(root):
    """Author-side preflight. Asset provenance still requires manual review."""
    import tomllib
    config = root / "task.toml"
    if not config.is_file():
        return
    metadata = tomllib.loads(config.read_text(encoding="utf-8-sig")).get("metadata", {})
    if metadata.get("development_type") != "T3":
        return
    if metadata.get("vl_dependency") != "否":
        raise CheckerError("T3 requires vl_dependency = 否 and no solver-facing reference images")
    inputs = root / "environment" / "inputs"
    docs = [root / "instruction.md"]
    for path in inputs.rglob("*"):
        rel = path.relative_to(inputs)
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".avif", ".tiff"}:
            if len(rel.parts) == 1 or rel.parent == Path("assets"):
                raise CheckerError(f"T3 loose picture {rel}. Keep references private and put game art in asset folders.")
        if path.is_dir() and path.name.casefold() in {"refs", "references", "reference_images", "screenshots"}:
            if len(rel.parts) == 1 or rel.parent == Path("assets"):
                raise CheckerError(f"T3 reference folder must be kept outside solver inputs: {rel}")
        if path.suffix.lower() in {".md", ".txt", ".html", ".htm"} and path.is_file():
            if rel.parts[:2] not in {("assets", "starter"), ("assets", "resources")}:
                docs.append(path)
    for doc in docs:
        if not doc.is_file():
            continue
        body = doc.read_text(encoding="utf-8-sig", errors="replace").replace("\\", "/")
        if re.search(r"!\[[^\]]*\]\s*[\[(]|<img\b|data:image/|\bassets/refs/", body, re.I):
            raise CheckerError(f"T3 public instructions may not supply reference images: {doc.relative_to(root)}")


def check_assets(root):
    """Every asset is inside the package, and what the model is given is listed."""
    check_t3_images(root)
    inputs = root / "environment" / "inputs" / "assets"
    start, finished, listed = inputs / "starter", root / "solution" / "project", inputs / "supplied.md"
    from find_engine import find_engine
    engine, faults = find_engine(), []
    for name, project in (("the start", start), ("the finished version", finished)):
        faults += [f"{name}: {f}" for f in asset_faults(project, engine)]
    folders = sorted({p.relative_to(start / "Content").parts[0] for p in (start / "Content").rglob("*")
                      if p.suffix.lower() in (".uasset", ".umap")} - {"Developers", "Collections"})
    folders = [f for f in folders if not f.startswith("__")]
    text = listed.read_text(encoding="utf-8-sig", errors="replace") if listed.is_file() else ""
    if "FILL" in text:
        faults.append("supplied.md is not filled in")
    faults += [f"supplied.md doesn't list {Path(f).stem}, which is in the start's Content folder" for f in folders
               if Path(f).stem.lower() not in text.lower()]
    if faults:
        print("\nSTOPPED: the task doesn't carry everything it needs.\n\nWhat is wrong:\n  " + "\n  ".join(faults[:40]) +
              (f"\n  and {len(faults) - 40} more" if len(faults) > 40 else "") +
              "\n\nWhy it matters: the model has no internet, and Unreal shows a plain grey material or nothing at all instead of "
              "failing.\nWhat to do: move what is missing into the project, or take out what uses it. If it is only an old name, "
              "open that asset in Unreal and save it again. List everything supplied in supplied.md.\nTell the maker now: what was "
              "missing and what you did.\n", flush=True)
        return 2
    say("every asset is inside the package" + ("" if engine else ", but Unreal wasn't found, so plugins weren't checked"))
    return 0


# --- the project ------------------------------------------------------------------------------------------------------

def digest(folder):
    """One value for a project's own files, whatever was built in it."""
    h, n = hashlib.sha256(), 0
    for p in sorted(Path(folder).rglob("*"), key=lambda p: p.as_posix().lower()):
        rel = p.relative_to(folder)
        if p.is_file() and not BUILT & set(rel.parts):
            h.update(rel.as_posix().lower().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
            n += 1
    return {"files": n, "sha256": h.hexdigest()}


def mark(value):
    """A short value that changes when `value` does."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def play_mark(checks, play):
    """What a saved play depends on. Whether it is quick, or how many run at once, changes nothing in it."""
    files = [p for p in sorted((HERE / "inputs").rglob("*")) if p.is_file() and
             any("{grader}" in a and p.name in a for a in play["args"])]
    if any(row[1] == "focus_loss" for row in play.get("timeline") or []):
        files.extend(HERE / name for name in ("focus_probe.py", "desktop_guard.py", "window_play.py"))
    return mark([{k: v for k, v in play.items() if k != "quick"}, checks.ENDED,
                 checks.WINDOW_TITLE if play.get("timeline") else None,
                 [hashlib.sha256(p.read_bytes()).hexdigest() for p in files]])


def open_shared(path, limit_s=1.0):
    """Open a file the game may be writing. Unreal holds it alone for each row, and Windows refuses a read just then."""
    until = time.monotonic() + limit_s
    while True:
        try:
            return open(path, "rb")
        except PermissionError:
            if time.monotonic() >= until:
                raise
            time.sleep(0.002)


def rows_of(path, tail=None):
    """The JSON rows of a file, however each is spaced. A row cut short by a crash is left out.

    With a tail it is read while the game runs: a file the game never lets go of has no rows yet."""
    if not Path(path).is_file():
        return []
    try:
        file = open_shared(path)
    except PermissionError:
        if tail:
            return []
        raise
    with file as f:
        if tail:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail))
        text = f.read().decode("utf-8-sig", errors="replace")
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def has_ended(path, ended):
    return any(all(row.get(k) == v for k, v in ended.items()) for row in rows_of(path, 65536))


def fill(args, folder):
    return [a.replace("{out}", str(folder)).replace("{grader}", str(HERE)) for a in args]


def score_mark():
    """What a score depends on, beside the plays."""
    return score_inputs.score_mark(TESTS)


def package_marks():
    """The finished game and what the model gets, as they are in this package folder now."""
    root = TESTS.parent
    game, text, inputs = root / "solution" / "project", root / "instruction.md", root / "environment" / "inputs"
    if not (game.is_dir() and text.is_file() and inputs.is_dir()):
        raise CheckerError("run this from the package folder's tests\\grader, not from C:\\tests")
    return {"game": digest(game)["sha256"], "inputs": mark([hashlib.sha256(text.read_bytes()).hexdigest(), digest(inputs)])}


def stable_archive(exe, out):
    """Give identical packaged binaries a predictable path in a clean artifacts tree.

    Keep build logs and caches in their private run-* folder. Never overwrite or
    execute an existing destination, even when two identical builds run together.
    """
    archive = next((p for p in exe.parents if p.name == "archive" and p.parent.parent == out), None)
    if not archive or not archive.parent.name.startswith("run-"):
        return exe
    fingerprint = hashlib.sha256()
    for binary in sorted(archive.rglob("*.exe")):
        fingerprint.update(binary.relative_to(archive).as_posix().encode() + b"\0")
        with binary.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                fingerprint.update(chunk)
    target = out / ("game-" + fingerprint.hexdigest()[:24])
    if target.exists():
        return exe
    try:
        archive.rename(target)
    except OSError:
        return exe  # a file is in use, or the destination was claimed
    moved = target / exe.relative_to(archive)
    result = out / "result.json"
    if result.is_file():
        data = json.loads(result.read_text(encoding="utf-8"))
        if data.get("exe") == str(exe):
            data["exe"] = str(moved)
            result.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return moved


def resolve_packaged_exe(exe):
    """Prefer the inner Windows/<Game>/Binaries/Win64/<Game>.exe over an outer UE bootstrapper stub."""
    path = Path(exe)
    parts_low = [part.lower() for part in path.parts]
    if len(parts_low) >= 3 and parts_low[-3:-1] == ["binaries", "win64"]:
        return path
    parent = path.parent
    direct = parent / path.stem / "Binaries" / "Win64" / path.name
    if direct.is_file() and direct.stat().st_size > 0:
        return direct
    bin_dir = parent / path.stem / "Binaries" / "Win64"
    if bin_dir.is_dir():
        exes = [p for p in sorted(bin_dir.glob("*.exe")) if p.is_file() and p.stat().st_size > 0]
        if exes:
            preferred = [p for p in exes if not p.stem.lower().endswith("-cmd")]
            return preferred[0] if preferred else exes[0]
    if parent.is_dir():
        for child in sorted(parent.iterdir()):
            if not child.is_dir() or child.name.lower() == "engine":
                continue
            cand = child / "Binaries" / "Win64" / path.name
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
    return path


def scheduled(kind):
    def wrap(fn):
        @functools.wraps(fn)
        def call(*args, **kwargs):
            limit = CLOCK.get("limit") or effective_time_limit()[0]
            with job_slots.slot(kind, timeout=min(time_left(), limit),
                                report=lambda state, why: say(f"{kind} {state}: {why}")):
                time_left()
                return fn(*args, **kwargs)
        return call
    return wrap


@scheduled("build")
def package():
    """(game exe, None), or (None, why) when the project itself does not build."""
    from find_engine import MISSING, find_engine
    engine = find_engine(log=say)
    if engine is None:
        raise CheckerError(MISSING)
    # Longer than 8 characters: Windows looks up a name that could be a short (8.3) one in its parent folder. A
    # restricted build account may not list that folder, and Unreal then gets a cut-off temporary folder.
    out = ARTIFACTS / "packaged-build"
    timeout_s = int(min(3600, time_left())) or 1
    pkg_script = SHARED / "win_package" / "package.py"
    if winbox.is_enabled():
        runner_dir = out / "_runner"
        runner_dir.mkdir(parents=True, exist_ok=True)
        staged = runner_dir / "package.py"
        shutil.copy2(pkg_script, staged)
        cmd = [sys.executable, "-I", "-X", "utf8", str(staged), "--project",
               str(PROJECT / "UEGame.uproject"), "--out", str(out), "--engine-root", engine,
               "--timeout", str(timeout_s)]
        cmd = winbox.wrap_windows_cmd(cmd, timeout_s=timeout_s + 60, project=PROJECT, writable=[out], cwd=PROJECT)
    else:
        cmd = [sys.executable, "-X", "utf8", str(pkg_script), "--project",
               str(PROJECT / "UEGame.uproject"), "--out", str(out), "--engine-root", engine,
               "--timeout", str(timeout_s)]
    run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if run.returncode == 0:
        exe = stable_archive(Path(run.stdout.strip().splitlines()[-1]), out)
        return resolve_packaged_exe(exe), None
    why = run.stderr.strip()[-1500:]
    if run.returncode == 1:
        return None, why
    raise CheckerError("packaging failed on this PC: " + why)


# --- plays ------------------------------------------------------------------------------------------------------------

MARKS = {}  # the plays being made: name -> play_mark


class Play:
    """One saved play, as a check reads it."""

    def __init__(self, folder):
        self.folder = Path(folder)
        saved = json.loads((self.folder / "play.json").read_text(encoding="utf-8"))
        self.name, self.ended, self.seconds = saved["name"], saved["ended"], saved["seconds"]

    @property
    def ok(self):
        """The game played to its end. Otherwise `ended` says why: crashed, stalled, timeout, closed (it quit by
        itself) or no window."""
        return self.ended == "ok"

    def status(self):
        """The rows of the status file: what the game says about itself. Never enough alone to earn points."""
        return rows_of(self.folder / "status.jsonl")

    def waits(self):
        """What the timeline waited for, and whether it came: [{"wait": {...}, "met": true, "waited_s": 2.1}]."""
        return rows_of(self.folder / "waits.jsonl")

    def focus_interval(self, seconds):
        """Checked video times for the explicit live focus_loss action."""
        import focus_probe
        try:
            return focus_probe.interval(self.folder, seconds)
        except (ValueError, OSError, TypeError, IndexError, KeyError) as exc:
            raise CheckerError(f"{self.name}: invalid focus evidence: {exc}") from None

    def shots(self):
        return sorted(self.folder.rglob("*.png"))

    def log(self):
        found = sorted(self.folder.rglob("game.log"))
        return found[0].read_text(encoding="utf-8", errors="replace") if found else ""


def save(folder, name, ended, started):
    (folder / "play.json").write_text(json.dumps({"name": name, "ended": ended, "mark": MARKS.get(name),
                                                  "seconds": round(time.monotonic() - started, 1)}), encoding="utf-8")
    say(f"play {name}: {ended}")


@scheduled("headless")
def headless(exe, play, folder, ended):
    """A play without a window. The last row of the status file ends it, not the game closing."""
    import game_exit
    cap = min(play.get("cap_s", 900), time_left())
    folder.mkdir(parents=True)
    status, started = folder / "status.jsonl", time.monotonic()
    flags = list(getattr(game_exit, "FLAGS", ()))
    cmd = [str(exe), NO_UDP, NO_PRECACHE, "-notraceserver", *flags, *fill(play["args"], folder),
           "-nullrhi", "-nosound", "-nosplash", "-unattended",
           f"-abslog={folder / 'game.log'}"]
    if winbox.is_enabled():
        pkg_root = winbox.packaged_game_root(exe)
        cmd = winbox.wrap_windows_cmd(
            cmd,
            timeout_s=cap if math.isfinite(cap) else 900,
            project=pkg_root,
            writable=[folder],
            cwd=Path(exe).resolve().parent,
            reacl_project=False,
        )
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    how = game_exit.wait(proc, lambda: has_ended(status, ended), grace_s=30, stall_s=play.get("stall_s", 180),
                         output=status, cap_s=cap)
    if how in ("timeout", "stalled"):
        time_left()  # cut short by the check's own limit: not the game's fault
    if isinstance(how, int):
        how = "ok" if has_ended(status, ended) else "closed" if how == 0 else "crashed"
    save(folder, play["name"], "ok" if how == "ended" else how, started)


def window_ending(why):
    """How a window play that stopped early ended, or None when the PC and not the game is to blame."""
    found = re.search(r"game exited during window startup \((-?\d+)\)|ended early \(game=(-?\d+)", why)
    if found:
        return "closed" if int(found[1] or found[2]) == 0 else "crashed"
    return "no window" if re.search(r"no (?:visible|foreground) \S+ game window|game window did not fit", why) else None


@scheduled("desktop")
def window(exe, play, folder, title):
    """A play in a window of 1200 by 675 with real key presses and mouse moves."""
    import game_exit
    left = time_left()
    folder.mkdir(parents=True)
    timeline, started = folder / "timeline.json", time.monotonic()
    timeline.write_text(json.dumps(play["timeline"]), encoding="utf-8")
    extra = ["--relative"] if any(row[1] == "relative" for row in play["timeline"]) else []
    winbox_args = []
    if winbox.is_disabled():
        winbox_args = ["--no-winbox"]
    elif winbox.is_enabled():
        winbox.prepare_candidate_dir(folder)
        winbox_args = ["--winbox-scope", winbox.scope_sid()]
    run = subprocess.Popen([sys.executable, "-X", "utf8", str(HERE / "window_play.py"), *winbox_args,
                            "--timeline", str(timeline), "--output", str(folder / "window"), "--title", title,
                            "--warmup", str(play.get("warmup", 5)), *extra, str(exe), *fill(play["args"], folder)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    try:
        said, _ = run.communicate(timeout=None if left == float("inf") else left)
    except subprocess.TimeoutExpired:
        game_exit.kill_tree(run)
        time_left()
        raise CheckerError(f"play {play['name']} did not end in time") from None
    ended, why = "ok", said.strip()[-1500:]
    if run.returncode:
        if INTERRUPTED in why:
            raise Interrupted(why.rsplit(INTERRUPTED, 1)[1].strip().splitlines()[0])
        (folder / "play-error.txt").write_text(why, encoding="utf-8")
        if run.returncode == CANDIDATE_CRASH_EXIT:
            ended = "crashed"
        else:
            ended = window_ending(why)
            if ended is None:
                raise CheckerError(f"play {play['name']}: {why}")
    save(folder, play["name"], ended, started)


def window_queue(exe, title, pending, root):
    """Retry only interrupted trials. Leave no score or partial evidence on exhaustion."""
    if not pending:
        return
    journal = root.parent / "desktop-events.jsonl"
    queue = list(pending)
    attempts = {}
    consecutive = 0
    deferred = []
    while queue:
        time_left()
        p = queue.pop(0)
        name = p["name"]
        folder = root / name
        if folder.parent != root or folder.exists() or folder.is_symlink() or name in (".", ".."):
            raise CheckerError(f"Expected a fresh play folder under {root}: {name}")
        try:
            window(exe, p, folder, title)
        except Interrupted as error:
            attempts[name] = count = attempts.get(name, 0) + 1
            consecutive += 1
            if count < 3:
                queue.append(p)
            else:
                deferred.append(p)
            remaining = [q["name"] for q in deferred + queue]
            with journal.open("a", encoding="utf-8") as log:
                log.write(json.dumps(dict(at=time.time(), play=name, attempt=count,
                                          reason=str(error), pending=remaining)) + "\n")
            say(f"{name}: {error}. Input stopped. Discarding the interrupted attempt.")
            # Only this attempt's new folder. Never remove a previously saved play.
            if folder.exists() and not (folder / "play.json").exists():
                shutil.rmtree(folder)
            if consecutive >= 3:
                deferred.extend(queue)
                break
            if queue:
                time.sleep(min((5, 20)[consecutive - 1], time_left()))
        else:
            consecutive = 0
    if deferred:
        names = ", ".join(p["name"] for p in deferred)
        raise CheckerError(f"Desktop unavailable. Pending: {names}. Keep completed plays. "
                           f"Once clear, resume with --update \"{root.parent}\" (preserve --quick if used).")


def play_all(exe, checks, plays, root):
    MARKS.update({p["name"]: play_mark(checks, p) for p in plays})
    quiet = [p for p in plays if not p.get("timeline")]
    with ThreadPoolExecutor(max_workers=getattr(checks, "SIDE_BY_SIDE", 2)) as pool:
        for job in [pool.submit(headless, exe, p, root / p["name"], checks.ENDED) for p in quiet]:
            job.result()
    window_queue(exe, checks.WINDOW_TITLE, [p for p in plays if p.get("timeline")], root)


# --- the score --------------------------------------------------------------------------------------------------------

def chosen(checks, quick):
    plays = [p for p in checks.PLAYS if p.get("quick")] if quick else checks.PLAYS
    if not plays:
        raise CheckerError("checks.py has no plays" + (' marked "quick"' if quick else ""))
    return plays


def check_coverage(ids, checks):
    """Check wiring without building, playing or invoking a judge."""
    registry = getattr(checks, "CHECKS", None)
    if not isinstance(registry, dict) or not registry:
        raise CheckerError("checks.py needs a nonempty CHECKS dictionary")
    expected = set(ids)
    issues = []
    for label, keys in (("missing", expected - registry.keys()),
                        ("unexpected", registry.keys() - expected),
                        ("not callable", [k for k, v in registry.items() if not callable(v)])):
        if keys:
            issues.append(label + ": " + ", ".join(sorted(map(str, keys))))
    if issues:
        raise CheckerError("CHECKS coverage: " + "; ".join(issues))


def score(items, checks, folder, quick=False, *, pending=None, only=None):
    """Every item's level from the saved plays. A check that breaks is the checker's fault, never a lost point."""
    selected = items
    if only is not None:
        known = {item["id"] for item in items}
        unknown = sorted(set(only) - known)
        if unknown:
            raise CheckerError("unknown rubric id(s): " + ", ".join(unknown))
        only_set = set(only)
        selected = [item for item in items if item["id"] in only_set]
        if not selected:
            raise CheckerError("--only requires at least one rubric id")
    names = [p["name"] for p in chosen(checks, quick)]
    saved = {p.parent.name: p.parent for p in (Path(folder) / "plays").glob("*/play.json")}
    plays = {name: Play(saved[name]) for name in names if name in saved}
    missing = [name for name in names if name not in plays]
    if missing:
        raise CheckerError("plays were not made: " + ", ".join(missing))
    for plan in chosen(checks, quick):
        for row in plan.get("timeline") or []:
            if row[1] == "focus_loss" and plays[plan["name"]].ok:
                plays[plan["name"]].focus_interval(row[2])
    rows, levels = [], {}
    judged = judge_budget(items)
    for item in selected:
        check = checks.CHECKS.get(item["id"])
        if check is None:
            raise CheckerError(f"{item['id']} has no check in checks.py")
        try:
            level, why = visual_judge.run_check(item, check, plays, judged)
        except Exception:
            raise CheckerError(f"{item['id']}: the check itself broke:\n{traceback.format_exc()}") from None
        if isinstance(level, sol_client.Pending):
            if pending is None or item["id"] not in judged:
                raise CheckerError("Stage C requires a formal declared check")
            pending.append(level)
            continue
        allowed = {0, 1} if item["type"] == "binary" else LEVELS
        if level not in allowed:
            raise CheckerError(f"{item['id']}: level {level!r} is not one of {sorted(allowed)}")
        levels[item["id"]] = level
        rows.append({"id": item["id"], "weight": item["weight"], "level": level, "why": why,
                     "description": item["description"]})
        if item["weight"] < 0:
            rows[-1].update(occurrence=level, satisfaction=1 - level)
        say(f"{item['id']} weight {item['weight']:>3} level {level}: {why}")
    if pending:
        if {p.question["question_id"] for p in pending} != judged:
            raise CheckerError("Incomplete Stage C questions")
        return None, rows
    if only is not None:
        return None, rows
    return total(items, levels), rows


def finish(reward, rows, reason="", quick=False):
    if not (isinstance(reward, (int, float)) and math.isfinite(reward) and 0 <= reward <= 1):
        raise CheckerError(f"the score {reward!r} is not from 0 to 1")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    status_payload = None
    if not quick:
        REWARD.parent.mkdir(parents=True, exist_ok=True)
        REWARD.write_text(json.dumps({"reward": reward}), encoding="utf-8")
        (REWARD.parent / "reward.txt").write_text(f"{reward}\n", encoding="utf-8")
        status_payload = write_status("scored", unfinished_stages=[])
    record = dict(score=reward, reason=reason, mark=score_mark(), items=rows)
    if not quick:
        record["status"] = "scored"
        record["exit_code"] = 0
        if status_payload is not None:
            record["elapsed_s"] = status_payload["elapsed_s"]
    manifest = TESTS.parent / "task.toml"
    if manifest.is_file() and not quick:
        import tomllib
        meta = tomllib.loads(manifest.read_text(encoding="utf-8-sig")).get("metadata", {})
        for key in ("task_id", "task_version"):
            if key in meta:
                record[key] = meta[key]
    (ARTIFACTS / ("quick.json" if quick else "score.json")).write_text(
        json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    say(f"{'estimate' if quick else 'score'} {reward} {reason}")


def grade(items, checks, quick):
    started = time.monotonic()
    CLOCK["started"] = started
    CLOCK["done_stages"] = set()
    if not (PROJECT / "UEGame.uproject").is_file():
        CLOCK["done_stages"].update(STAGES)
        return finish(0.0, [], "there is no UEGame.uproject in the hand-back", quick)
    if (ARTIFACTS / "plays").exists():
        raise CheckerError(f"{ARTIFACTS} still holds an earlier grade: move it away first")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "project.json").write_text(json.dumps(digest(PROJECT)), encoding="utf-8")
    limit, limit_src = effective_time_limit()
    CLOCK["limit"] = limit
    CLOCK["ends"] = started + limit
    say(f"time budget {limit:.0f} s ({limit_src})")
    if winbox.is_enabled():
        try:
            winbox.preflight_isolation(grader_root=HERE, logs_root=REWARD.parent, cand_dir=PROJECT)
        except Exception as exc:
            raise CheckerError(f"isolation preflight failed: {exc}") from None
    exe, why = package()
    CLOCK["done_stages"].add("package")
    if exe is None:
        CLOCK["done_stages"].update(STAGES)
        return finish(0.0, [], "the project does not build: " + why, quick)
    if winbox.is_enabled():
        winbox.prepare_packaged_root(exe)
    play_all(exe, checks, chosen(checks, quick), ARTIFACTS / "plays")
    CLOCK["done_stages"].add("plays")
    pending = []
    reward, rows = score(items, checks, ARTIFACTS, quick, pending=None if quick else pending)
    if pending:
        write_status("pending", unfinished_stages=["score"])
        sol_client.publish(sol_client.broker_path(), rows, pending, check_time=time_left)
        return
    CLOCK["done_stages"].add("score")
    finish(reward, rows, quick=quick)
    say(f"built, played and scored in {(time.monotonic() - started) / 60:.0f} minutes")


def baseline(items, checks, folder, quick):
    """The untouched start has to earn nothing from the checks themselves. A total of 0 isn't enough: points can hide
    behind deductions."""
    _, rows = score(items, checks, folder, quick)
    paid = [r for r in rows if r["level"]]
    if paid:
        print("\nSTOPPED: the checker doesn't give the untouched start a clean zero.\n\nWhich items:\n  " + "\n  ".join(
            f"{r['id']} ({r['weight']:+}): {r['description']} Level {r['level']}: {r['why']}" for r in paid) +
              "\n\nWhy it matters: those points measure what was already there, not what the model did.\nWhat to do: make the "
              "check look for the change itself, or take the item out. Never make the start score 0 by recognising it.\n"
              "Tell the maker now: which items, and what you changed.\n", flush=True)
        return 2
    say(f"the untouched start earns nothing and loses nothing on all {len(rows)} items" + (" (quick plays only)" if quick else ""))
    return 0


def out_of_date(folder, checks, quick):
    """The names of the plays in a saved result that are missing or were made from an older play."""
    old = []
    for play in chosen(checks, quick):
        path = Path(folder) / "plays" / play["name"] / "play.json"
        if not path.is_file() or json.loads(path.read_text(encoding="utf-8")).get("mark") != play_mark(checks, play):
            old.append(play["name"])
    return old


def write_rescore(items, checks, folder, quick, only=None):
    reward, rows = score(items, checks, folder, quick, only=only)
    if only is not None:
        only_ids = [r["id"] for r in rows]
        out = folder / f"partial-rescore-{time.strftime('%Y%m%d-%H%M%S')}.json"
        out.write_text(json.dumps({"partial": True, "only": only_ids, "mark": score_mark(), "items": rows},
                                  indent=1, ensure_ascii=False), encoding="utf-8")
        say(f"partial rescore ({', '.join(only_ids)}), written to {out}")
        return
    out = folder / f"rescore-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"score": reward, "mark": score_mark(), "items": rows}, indent=1, ensure_ascii=False),
                   encoding="utf-8")
    say(f"{'estimate' if quick else 'score'} {reward}, written to {out}")


def update(items, checks, folder, quick):
    """Bring a saved result up to date with the fewest plays. The same project has to be in C:\\workspace\\exports."""
    old = out_of_date(folder, checks, quick)
    if old:
        if json.loads((folder / "project.json").read_text(encoding="utf-8")) != digest(PROJECT):
            raise CheckerError(f"{PROJECT} is not the project this result was made from")
        for name in old:
            if (folder / "plays" / name).exists():
                (folder / "plays" / name).rename(folder / f"old-{name}-{time.strftime('%Y%m%d-%H%M%S')}")
        exe, why = package()
        if exe is None:
            raise CheckerError("this project built before and does not now: " + why)
        if winbox.is_enabled():
            winbox.prepare_packaged_root(exe)
        play_all(exe, checks, [p for p in chosen(checks, quick) if p["name"] in old], folder / "plays")
    say(f"{len(old)} plays made, the others kept")
    write_rescore(items, checks, folder, quick)


def status(checks, task):
    """One line for each saved result and model run: up to date, or the least that has to be redone."""
    now, todo = package_marks(), 0
    for kind, depends, redo in (("results", "game", "REMAKE this build from the finished game and check it again"),
                                ("runs", "inputs", "RUN THE MODEL AGAIN: what it was given has changed")):
        for folder in sorted(p for p in (task / kind).glob("*") if p.is_dir()):
            stamp, saved = folder / "made_from.json", folder / "artifacts" if kind == "runs" else folder
            scores = [p for p in saved.glob("*.json") if re.match(r"(score|quick|rescore-.*)\.json$", p.name)]
            quick = (saved / "quick.json").is_file() and not (saved / "score.json").is_file()
            if not stamp.is_file():
                line = "NOT STAMPED: can't tell what it was made from"
            elif json.loads(stamp.read_text(encoding="utf-8"))[depends] != now[depends]:
                line = redo
            elif not scores:
                line = "CHECK IT: it has no score yet"
            elif (saved / "plays").is_dir() and out_of_date(saved, checks, quick):
                line = "UPDATE: only these plays again: " + ", ".join(out_of_date(saved, checks, quick))
            elif (saved / "plays").is_dir() and json.loads(max(scores, key=lambda p: p.stat().st_mtime).read_text(
                    encoding="utf-8")).get("mark") != score_mark():
                line = "RESCORE: no playing needed"
            else:
                line = "up to date"
            todo += line != "up to date"
            say(f"{kind}/{folder.name}: {line}")
    say(f"{todo} to redo" if todo else "everything is up to date")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--rescore", type=Path)
    parser.add_argument("--only", nargs="+", metavar="ID")
    parser.add_argument("--update", type=Path)
    parser.add_argument("--stamp", type=Path)
    parser.add_argument("--status", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--check-rubric", action="store_true")
    parser.add_argument("--check-coverage", nargs="+", metavar="ID")
    parser.add_argument("--check-text", action="store_true")
    parser.add_argument("--check-assets", action="store_true")
    parser.add_argument("--same-as", type=Path)
    parser.add_argument("--no-winbox", action="store_true")
    args = parser.parse_args()
    if args.no_winbox:
        os.environ[winbox.DISABLE_ENV] = "1"
    saved = args.rescore or args.update or args.status or args.baseline
    formal_run = not (args.check_text or args.same_as or args.check_assets or args.stamp or args.check_coverage
                      or saved or args.check_rubric or args.quick)
    CLOCK["started"] = time.monotonic()
    CLOCK["done_stages"] = set()
    try:
        if args.only and not args.rescore:
            raise CheckerError("--only can only be used with --rescore")
        if args.check_text:
            return check_text(TESTS.parent)
        if args.same_as:
            return same_as(TESTS.parent, args.same_as)
        if args.check_assets:
            return check_assets(TESTS.parent)
        if args.stamp:
            args.stamp.mkdir(parents=True, exist_ok=True)
            (args.stamp / "made_from.json").write_text(json.dumps(package_marks()), encoding="utf-8")
            say(f"stamped {args.stamp}")
            return 0
        if args.check_coverage:
            import checks
            check_coverage(args.check_coverage, checks)
            say(f"{len(checks.CHECKS)} pilot checks registered (execution still required)")
            return 0
        if formal_run:
            path = sol_client.broker_path()
            if path is not None:
                path.unlink(missing_ok=True)
            for stale in (REWARD, REWARD.parent / "reward.txt", REWARD.parent / "status.json"):
                if stale.exists():
                    stale.unlink()
        if args.status:
            import checks
            status(checks, args.status)
            return 0
        items = load_rubric()
        import checks
        check_coverage([item["id"] for item in items], checks)
        if args.check_rubric:
            say(f"rubric.json is allowed: {len(items)} items")
            return 0
        if args.baseline:
            return baseline(items, checks, args.baseline, args.quick)
        if args.rescore:
            write_rescore(items, checks, args.rescore, args.quick, only=args.only)
            return 0
        if args.update:
            update(items, checks, args.update, args.quick)
            return 0
        grade(items, checks, args.quick)
        return 0
    except DeadlineError as error:
        say(f"CHECKER ERROR, no score: {error}")
        if formal_run:
            for stale in (REWARD, REWARD.parent / "reward.txt"):
                stale.unlink(missing_ok=True)
            unfinished = [s for s in STAGES if s not in CLOCK["done_stages"]]
            write_status("deadline", unfinished_stages=unfinished, reason=str(error))
    except CheckerError as error:
        say(f"CHECKER ERROR, no score: {error}")
        if formal_run:
            for stale in (REWARD, REWARD.parent / "reward.txt"):
                stale.unlink(missing_ok=True)
            unfinished = [s for s in STAGES if s not in CLOCK["done_stages"]]
            write_status("error", unfinished_stages=unfinished, reason=str(error))
    except Exception:
        tb = traceback.format_exc()
        say("CHECKER ERROR, no score:\n" + tb)
        if formal_run:
            for stale in (REWARD, REWARD.parent / "reward.txt"):
                stale.unlink(missing_ok=True)
            unfinished = [s for s in STAGES if s not in CLOCK["done_stages"]]
            write_status("error", unfinished_stages=unfinished, reason=tb.strip().splitlines()[-1] if tb.strip() else "error")
    return 2


if __name__ == "__main__":
    sys.exit(main())
