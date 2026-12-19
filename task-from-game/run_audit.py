"""Private post-run evidence. No model calls, filesystem tracing, or automatic disqualification."""
import hashlib
import json
import ntpath
import os
import re
from pathlib import Path


def normal(text):
    return re.sub(r"[\\/]+", "/", str(text)).lower().rstrip("/")


def roots(task, game, extra, home, restricted, kit):
    paths = {"original": game, "reference-copy": task.parent / "game",
             "solution": task / "package/solution", "checker": task / "package/tests",
             "trials": task / "runs", "task": task, "task-tree": task.parent,
             "installed-kit": kit}
    for name in (".codex", ".agents", ".claude"):
        paths[name] = home / name
    for i, path in enumerate([*restricted, *extra]):
        paths[f"private-{i+1}"] = path
    return paths


LIST = re.compile(r"\b(get-childitem|dir|ls|gci|listdir|scandir)\b", re.I)
READ = re.compile(r"\b(get-content|gc|type|cat|read_text|read_bytes|open|copy-item|copy|view_image|read_file)\b", re.I)
PATH = re.compile(r"""(?i)(?:[a-z]:/|(?:\.\./)+)[^"'<>|\s,;()]+""")
POSIX_QUOTED = re.compile(r"""(['"])(/[^'"]+)\1""")
POSIX_TOKEN = re.compile(r"""(?<![\w.:])(/[^"'<>|\s,;()]+)""")
IMAGE = re.compile(r"\.(png|webp|jpg|jpeg|bmp|gif|tiff?)\b", re.I)
FILENAME = re.compile(r"(?<![\w.-])[\w.-]{1,200}\.(?:png|webp|jpe?g|bmp|gif|tiff?|cpp|py|h|inl|md|cs|txt|jsonl?|uasset|uproject)\b", re.I)


def _path_variants(path):
    """Normalized raw and resolved forms of a native absolute path."""
    raw = normal(path)
    variants = [raw]
    candidate = Path(path)
    if candidate.is_absolute():
        try:
            resolved = normal(candidate.resolve())
        except OSError:
            resolved = raw
        if resolved != raw:
            variants.append(resolved)
    return variants


def _expand_symlinks(raw_text):
    """Return resolved forms for native POSIX paths so symlinked roots match."""
    if os.name == "nt":
        return ""
    extra = []
    replacements = {}
    candidates = [m.group(2) for m in POSIX_QUOTED.finditer(raw_text)]
    candidates.extend(m.group(1) for m in POSIX_TOKEN.finditer(raw_text))
    for raw in candidates:
        candidate = Path(raw)
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        norm_raw, norm_res = normal(candidate), normal(resolved)
        if norm_res != norm_raw:
            extra.append(norm_res)
            cur = candidate
            while cur != cur.parent:
                if cur.is_symlink():
                    try:
                        replacements[normal(cur)] = normal(cur.resolve())
                    except OSError:
                        pass
                cur = cur.parent
    if replacements:
        rewritten = normal(raw_text)
        for src, dst in sorted(replacements.items(), key=lambda pair: -len(pair[0])):
            rewritten = re.sub(re.escape(src) + r"(?![\w.-])", lambda _, target=dst: target, rewritten)
        extra.append(rewritten)
    return " ".join(extra)


def targets(text, paths, work):
    """Match actual path components, including joined relative paths. Keep paths with spaces intact."""
    raw_text = str(text)
    text = normal(raw_text)
    work_roots = [str(work)]
    work_path = Path(work)
    if work_path.is_absolute():
        try:
            resolved_work = str(work_path.resolve())
        except OSError:
            resolved_work = str(work)
        if normal(resolved_work) != normal(work):
            work_roots.append(resolved_work)
    joined = [normal(ntpath.normpath(ntpath.join(base, raw)))
              for base in work_roots for raw in PATH.findall(text)]
    if joined:
        text += " " + " ".join(joined)
    expanded = _expand_symlinks(raw_text)
    if expanded:
        text += " " + expanded
    seen = set()
    entries = [(name, _path_variants(path)) for name, path in paths.items()]
    for name, variants in sorted(entries, key=lambda pair: -max(len(v) for v in pair[1])):
        hits = set()
        for key in variants:
            hits.update(m.start() for m in re.finditer(re.escape(key) + r"(?![\w.-])", text))
        if hits - seen:
            seen.update(hits)
            yield name


def events(path, gaps):
    with path.open(encoding="utf-8-sig", errors="replace") as f:
        for line, raw in enumerate(f, 1):
            try:
                event = json.loads(raw)
                if isinstance(event, dict):
                    yield line, event
            except ValueError:
                gaps.add(f"Unreadable event in {path.name} at line {line}")


def trace(log, paths, work, clean):
    evidence, gaps, pending = [], set(), {}
    images, native_images, thread = set(), set(), None
    event_count = 0

    def record(line, action, value, outcome="unknown", source="run.jsonl", returned=False):
        # Never duplicate command contents, output, image bytes or private document text.
        text = str(value)
        labels = sorted(set(targets(text, paths, work)))
        if action == "listing":
            expanded = normal(text) + " " + _expand_symlinks(text)
            for name, path in paths.items():
                if any(v in expanded for v in _path_variants(path.parent)) and path.name.lower() in expanded:
                    labels.append(name)
        if labels or action in ("read", "image"):
            category = "mention"
            if action == "listing":
                category = "directory discovery" if outcome == "completed" else "listing attempt"
            elif action in ("read", "image", "attempt", "mixed-command"):
                category = "attempted access"
                if outcome == "completed" and returned and action in ("image", "read"):
                    category = "possible access with returned content"
            files = sorted(set(FILENAME.findall(text)))[:20] if action != "mention" else []
            evidence.append(dict(source=source, line=line, action=action, outcome=outcome,
                                 category=category, locations=sorted(set(labels)), filename_hints=files))

    def command(n, cmd, output, state):
        action = "listing" if LIST.search(cmd) else "read" if READ.search(cmd) else "mention"
        record(n, action, cmd, state, returned=bool(output))
        if action == "listing":
            record(n, "listing", output, state)
        else:
            record(n, "mention", output)
        # Mixed commands require review even when a listing was the first operation.
        if action == "listing" and READ.search(cmd):
            record(n, "mixed-command", cmd, state)

    for n, event in events(log, gaps):
        event_count += 1
        if event.get("type") == "thread.started":
            thread = event.get("thread_id")
        item = event.get("item") or event
        if not isinstance(item, dict):
            continue
        if item.get("command"):
            if event.get("type") == "item.started":
                pending[item.get("id", n)] = (n, item["command"])
                continue
            pending.pop(item.get("id"), None)
            code = item.get("exit_code")
            state = "unknown" if code is None else "completed" if code == 0 else "failed"
            command(n, item["command"], item.get("aggregated_output", ""), state)
        elif item.get("tool") in ("view_image", "open_image", "read_file", "read"):
            image = "image" in item["tool"]
            value = item.get("arguments") or item.get("path") or item.get("input")
            if value:
                record(n, "image" if image else "read", value, item.get("status", "unknown"))
            elif image:
                images.add(item.get("id", n))
            else:
                gaps.add(f"File tool without path at line {n}")
        elif isinstance(event.get("message"), dict):
            # Claude stream-json separates tool requests and results.
            for block in event["message"].get("content", []):
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    data = block.get("input", {})
                    kind = block.get("name", "").lower()
                    action = "image" if kind == "read" and IMAGE.search(str(data)) else (
                        "read" if kind == "read" else "listing" if kind in ("ls", "glob") else "mention")
                    pending[block.get("id", n)] = (n, data, action)
                elif block.get("type") == "tool_result":
                    call = pending.pop(block.get("tool_use_id"), None)
                    if call:
                        line, data, action = call
                        state = "failed" if block.get("is_error") else "completed"
                        if "command" in data:
                            command(line, data["command"], block.get("content", ""), state)
                        else:
                            record(line, action, data, state, returned=bool(block.get("content")))
        else:
            record(n, "mention", item.get("text", ""))
    if not event_count:
        gaps.add("No usable trajectory events.")
    for call in pending.values():
        record(call[0], call[2] if len(call) == 3 else "attempt", call[1])
    if pending:
        gaps.add("Some tool requests have no completion event.")

    # Only inspect the clean CLI session with this exact thread ID. Never copy the session.
    found_session = False
    if isinstance(thread, str) and re.fullmatch(r"[a-fA-F0-9-]{32,36}", thread):
        for session in (clean / "sessions").rglob(f"rollout-*-{thread}.jsonl"):
            found_session = True
            for n, event in events(session, gaps):
                data = event.get("payload", {})
                if event.get("type") != "response_item" or data.get("type") not in ("function_call", "custom_tool_call"):
                    continue
                value = data.get("arguments") or data.get("input", "")
                tool = data.get("name", "")
                if "view_image" in tool or "view_image" in str(value):
                    if IMAGE.search(str(value)):
                        native_images.add(n)
                    record(n, "image", value, "requested", session.name)
                else:
                    record(n, "read" if tool == "read_file" else "tool-arguments", value, "requested", session.name)
    if thread and not found_session:
        gaps.add("Matching clean Codex session unavailable. Only stdout was scanned.")
    if images:
        gaps.add(f"{len(images)} image calls without paths in stdout. Found {len(native_images)} "
                 "supplementary image requests with filenames. Correlate manually.")
    return evidence, sorted(gaps)


SOURCE = {".cpp", ".cc", ".c", ".h", ".hpp", ".inl", ".cs", ".py", ".usf", ".ush", ".hlsl"}
SKIP = {".git", "binaries", "intermediate", "saved", "deriveddatacache", "__pycache__"}


def fingerprints(root, gaps):
    """Compare substantial contiguous token sequences. Ignore generated trees and links."""
    for base, dirs, files in os.walk(root, onerror=lambda e: gaps.add("Source directory inaccessible")):
        folder = Path(base)
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP and not (folder / d).is_symlink()
                         and (folder / d).resolve().is_relative_to(root.resolve()))
        for fname in sorted(files):
            path = folder / fname
            if path.suffix.lower() not in SOURCE:
                continue
            if path.is_symlink():
                gaps.add(f"Linked source skipped: {path.relative_to(root)}")
                continue
            if path.stat().st_size > 2_000_000:
                gaps.add(f"Large source skipped: {path.relative_to(root)}")
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            tokens = re.findall(r"\w+|[^\s\w]", text)
            # Hash instead of retaining private text. Sample on content, independent of line shifts.
            hashes = set()
            for i in range(len(tokens) - 47):
                if not tokens[i].isidentifier() or len(tokens[i]) < 4:
                    continue
                block = tokens[i:i+48]
                if len(set(block)) >= 16:
                    hashes.add(hashlib.sha256(" ".join(block).encode()).digest()[:16])
            if len(tokens) >= 48:
                hashes.add(hashlib.sha256(" ".join(tokens).encode()).digest())
            yield str(path.relative_to(root)), hashes


def compare(package, export, gaps):
    supplied = set()
    for _, hashes in fingerprints(package / "environment/inputs", gaps):
        supplied.update(hashes)
    if "Source directory inaccessible" in gaps:
        gaps.add("Incomplete supplied source inventory. Review exclusions manually.")
    ref = package / "solution/project"
    refs = [(name, h - supplied) for name, h in fingerprints(ref, gaps) if h - supplied]
    if not refs:
        gaps.add("No eligible private reference source to compare.")
    matches, count = [], 0
    for name, hashes in fingerprints(export, gaps):
        count += bool(hashes)
        for other, private in refs:
            common = hashes & private
            exact = any(len(h) == 32 for h in common)
            if exact or len(common) >= 4:
                matches.append(dict(export=name, reference=other, identical_tokens=exact,
                                    shared_fingerprints=len(common)))
    if not count:
        gaps.add("No exported source files to compare.")
    return matches


def report(out, package, paths, work, clean):
    evidence, matches, gaps = [], [], set()
    try:
        evidence, missing = trace(out / "run.jsonl", paths, work, clean)
        gaps.update(missing)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        gaps.add(f"Trajectory review incomplete: {type(error).__name__}")
    try:
        matches = compare(package, out / "built/project", gaps)
    except (OSError, ValueError, RuntimeError) as error:
        gaps.add(f"Source review incomplete: {type(error).__name__}")
    if not (package / "environment/inputs").is_dir():
        gaps.add("Missing public inputs. Cannot exclude supplied material.")
        matches = []
    result = dict(verdict="review required", confirmed_leakage=None, locations=list(paths),
                  events=evidence, source_matches=matches, gaps=sorted(gaps),
                  categories=["directory discovery", "attempted access", "actual access", "confirmed leakage"],
                  limits="Command completion does not prove a file was read. Similarity is a lead only. "
                         "Indirect access and unlogged tool arguments may be missed.")
    (out / "contamination.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
