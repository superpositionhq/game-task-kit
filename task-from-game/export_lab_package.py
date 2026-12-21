"""Export an authored buyer directory as a separate Lab Harbor 1.4 task (Python 3.11+)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import tempfile
import tomllib
import unicodedata
import zipfile
import warnings

from runner_preflight import OPTIONS, buyer_environment, check_environment_file, check_projects
from template.tests.grader import score_inputs


MAX_PACKAGE_BYTES = 10 << 30


def require(condition, message):
    if not condition:
        raise ValueError(message)


# All supported buyer headers use this same projection. Validate before applying
# runtime overrides so an override cannot mask a missing source field.
def buyer_metadata(source):
    require(source.get("version") in ("1.3", "1.8", "2.0.0")
            and source.get("artifacts") == ["/workspace/exports"], "unsupported buyer version or artifacts")
    for section, fields in {
        "metadata": ("task_id", "task_version", "expert_time_minutes", "category", "tags", "ue_version"),
        "environment": ("cpus", "memory_mb", "storage_mb"),
        "agent": ("timeout_sec",),
        "verifier": ("timeout_sec",),
    }.items():
        table = source.get(section)
        require(isinstance(table, dict), f"missing or invalid [{section}]")
        for key in fields:
            require(key in table, f"missing {section}.{key}")
    meta = source["metadata"]
    for key in ("task_id", "task_version", "ue_version"):
        require(isinstance(meta[key], str), f"invalid metadata.{key}")
    require(re.fullmatch(r"5\.\d+(?:\.\d+)?", meta["ue_version"]), f"invalid metadata.ue_version. Options: {OPTIONS}")
    return meta


def manifest(source, research=None, bundle=None, ue_version=None, *, preserve_grader=False):
    meta = buyer_metadata(source)
    engine = meta["ue_version"] if ue_version is None else ue_version
    key, version = meta["task_id"], meta["task_version"]
    require(key.upper() != "FILL" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", key), "task_id")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "task_version")
    require(re.fullmatch(r"5\.\d+\.\d+", engine), f"concrete UE5 patch required. Options: {OPTIONS}")
    minutes = meta["expert_time_minutes"]
    require(type(minutes) in (int, float) and 0 < minutes <= 12_000, "expert_time_minutes")
    require(isinstance(meta["tags"], list) and all(isinstance(t, str) for t in meta["tags"]), "tags")
    env = buyer_environment(source, ue_version, preserve_grader=preserve_grader)
    tables = {
        "": dict(schema_version="1.4", artifacts=source["artifacts"]),
        "metadata": dict(task_id=key, task_version=version, category="Software", tags=meta["tags"],
                         expert_time_estimate_hours=minutes / 60),
        "metadata.game_runtime": dict(engine_version=engine, target_platform="pc"),
        "environment": dict(env, workdir="/workspace"),
        "verifier.environment": env,
    }
    if research:
        task, revision = research
        require(all(s.strip() and len(s) <= 64 for s in research), "research identity")
        tables["metadata.lab"] = dict(research_task_id=task, research_version=revision)
    if bundle:
        digest, mount = bundle
        require(re.fullmatch("[a-f0-9]{64}", digest), "bundle sha256")
        require(mount.startswith("/workspace/inputs/") and all(
            p not in (".", "..") and re.fullmatch(r"[\w.-]+", p) for p in mount.split("/")[1:]), "mount_path")
        tables["metadata.lab.start_bundle"] = dict(sha256=digest, mount_path=mount)
    for role in ("agent", "verifier"):
        limit = source[role]["timeout_sec"]
        require(type(limit) in (int, float) and 0 < limit <= (86400 if research else 28800),
                f"{role} timeout outside budget (above 8h requires approved --research)")
        tables[role] = dict(timeout_sec=limit)
    tables["verifier"]["environment_mode"] = "separate"
    lines = []
    for name, fields in tables.items():
        if name:
            lines.append(f"\n[{name}]")
        lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items())
    if "mcp_servers" in source["environment"]:
        warnings.warn("Frozen stdio MCP declarations preserved for static validation. Lab cannot execute this ZIP.",
                      stacklevel=2)
        for server in source["environment"]["mcp_servers"]:
            lines.append("\n[[environment.mcp_servers]]")
            lines.extend(f"{key} = {json.dumps(value)}" for key, value in server.items())
    return "\n".join(lines) + "\n"


def read(path):
    return path.read_text(encoding="utf-8-sig")


def score_mark(root):
    """Read authored inputs as data only, using the kit's trusted implementation."""
    try:
        return score_inputs.score_mark(root / "tests")
    except OSError as exc:
        raise ValueError(f"cannot verify reference score mark: {exc}") from exc


def check_path(name):
    parts = name.split("/")
    require(len(name) <= 400 and not any(c in '\\:<>"|?*' or unicodedata.category(c) in
            ("Cc", "Cf", "Cs") for c in name) and all(
                part not in ("", ".", "..") and not part.endswith((".", " ")) for part in parts),
            f"unsafe archive path {name!r}")


def check_link(path):
    # Python 3.11 lacks is_junction. Reject all Windows reparse points before descent.
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    require(not stat.S_ISLNK(info.st_mode) and not reparse, f"symlink or junction {path}")


def walk(folder):
    for path in sorted(folder.iterdir()):
        check_link(path)
        if path.is_dir():
            yield from walk(path)
        else:
            yield path


def require_finished(record):
    require(isinstance(record, dict), "invalid reference record")
    state = record.get("status", "scored")
    if isinstance(state, dict):
        require_finished(state)
        state = state.get("status")
    require(state in ("scored", "finished", "completed")
            and not record.get("unfinished_stages") and not record.get("grader_errors")
            and all(record.get(k, True) is True for k in ("finished", "complete", "final"))
            and record.get("partial_score") is None, "unfinished reference")


def check_compact(files, meta, rubric):
    """Reject stale or partial evidence. Never fill in absent measured identities."""
    pair = [files.get("evidence/reference/" + k + ".json") for k in ("score", "summary")]
    if not any(pair):
        return
    require(all(pair), "incomplete compact reference")
    raw = pair[0][1].read_bytes()
    score, summary = json.loads(raw), json.loads(read(pair[1][1]))
    for record in (score, summary):
        require_finished(record)
        for field in ("task_id", "task_version", "grader_version"):
            expected = meta["task_version" if field == "grader_version" else field]
            require(record.get(field, expected) == expected, "compact reference identity conflict")
    require(all(score.get(k) == meta[k] for k in ("task_id", "task_version")), "unbound compact reference")
    require(summary.get("score_file_sha256") == hashlib.sha256(raw).hexdigest(), "compact reference checksum")
    if "levels" in score:
        levels = score["levels"]
        evidence = score.get("deduction_evidence", {})
        require(isinstance(levels, dict) and isinstance(evidence, dict), "invalid compact levels")
        for row in rubric:
            key = row.get("key", row["id"])
            if row["weight"] >= 0 or (key not in levels and row["id"] not in levels):
                continue
            entry = evidence.get(key)
            level = levels.get(row["id"], levels.get(key))
            require(isinstance(entry, dict) and entry.get("measured") is True
                    and type(level) in (int, float) and 0 <= level <= 1
                    and type(entry.get("level")) in (int, float) and entry["level"] == level
                    and not any(k in (score.get("unmeasured") or {}) for k in (row["id"], key)),
                    "unverified compact deduction")
    total = score.get("reward", score.get("score"))
    require(type(total) in (int, float) and 0 <= total <= 1, "invalid compact total")
    for record in (score, summary):
        require(any(k in record for k in ("score", "reward")), "missing compact total")
        for k in ("score", "reward"):
            require(type(record.get(k, total)) in (int, float) and record.get(k, total) == total,
                    "conflicting compact total")


def reference_files(folder, meta, rubric, root):
    """Only accept a complete, version-bound kit reference. Never synthesize missing results."""
    check_link(folder)
    records = {name: folder / name for name in ("machine.txt", "exit.txt", "status.json", "score.json", "reward.json")}
    require(all(p.is_file() and not p.is_symlink() for p in records.values()), "incomplete reference")
    version = meta["task_version"]
    require(re.fullmatch(r"(?:exit(?: code)?[:= ]*)?0", read(records["exit.txt"]).strip(), re.I), "reference exit")
    machine = read(records["machine.txt"])
    versions = re.findall(r"(?i)(?:task_version|grader_version|version|版本|grader|task)[:= (]+v?(\d+\.\d+\.\d+)", machine)
    require(set(versions) == {version}, "machine version")
    machine_ids = re.findall(r"(?im)\btask_id\s*[:=]\s*([^\s]+)", machine)
    require(all(key == meta["task_id"] for key in machine_ids), "machine task")
    status, score, reward = [json.loads(read(records[k + ".json"])) for k in ("status", "score", "reward")]
    require(score.get("task_id") == meta["task_id"], "reference task")
    require(score.get("task_version") == version, "reference version")
    require(score.get("mark") == score_mark(root), "missing or mismatched reference score mark")
    require(status["status"] in ("scored", "finished", "completed") and not status.get("unfinished_stages"),
            "unfinished reference")
    elapsed = status["elapsed_s"]
    require(type(elapsed) in (int, float) and 0 <= elapsed < float("inf"), "reference elapsed")
    for obj in (score, reward, status):
        require_finished(obj)
        require(obj.get("task_id", meta["task_id"]) == meta["task_id"], "reference task")
        for field in ("task_version", "grader_version"):
            require(obj.get(field, version) == version, "reference version")
        for field in ("elapsed_s", "elapsed", "elapsed_seconds"):
            require(obj.get(field, elapsed) == elapsed, "reference elapsed")
        for field in ("score", "reward"):
            value = obj.get(field, 1)
            require(type(value) in (int, float) and value == 1, "reference total")
    require("score" in score and "reward" in reward, "missing reference total")
    rows = {r["id"]: r for r in score["items"]}
    require(len(rows) == len(score["items"]) and rows.keys() == rubric.keys(), "reference items")
    for key, row in rows.items():
        penalty = rubric[key]["weight"] < 0
        require(type(row["level"]) in (int, float) and row["level"] == int(not penalty) and row.get("satisfaction", 1) == 1
                and row.get("occurrence", 0) == 0, f"reference item {key}")
        require(row.get("weight") == rubric[key]["weight"], "reference weight")
        require(row.get("description") == rubric[key]["description"], "reference description")
        require(row.get("measured") is not False and row.get("status") not in
                ("unverified", "skipped", "missing", "pending"), "unmeasured reference")
        if penalty:
            row["occurrence"] = row["level"]
            row["satisfaction"] = 1 - row["level"]
    if (root / "tests/grader/sol_items.json").exists():
        records["score.json"] = json.dumps(score, ensure_ascii=False, allow_nan=False)
    return records


# Exact paths and SHA-256 of the still-compressed resources. Never unpack them.
_PYTHON = "tests/python/Lib/site-packages/"
_BLENDER = "tests/blender/5.2/python/lib/site-packages/"
_NUMPY_DATA = {
    "generator_pcg64_np121.pkl.gz": "11f43e5fbd0a9078010055f6a483dc09497830d3f564d44e697394ef9bdd8aa3",
    "generator_pcg64_np126.pkl.gz": "7cdf1d78d5715fe1c42c0d5e219df691db58bdce21c0ac9aeb0bf4d0625e1f46",
    "sfc64_np126.pkl.gz": "3156b5ca5172ec350f81404afa821e292755978518122377019ec6dec773cdac",
}
VENDORED_ARCHIVES = {
    **{prefix + "numpy/random/tests/data/" + name: digest
       for prefix in (_PYTHON, _BLENDER) for name, digest in _NUMPY_DATA.items()},
    _BLENDER + "pkg_resources/tests/data/my-test-package-zip/my-test-package.zip":
        "01845c437f4655e3cf9cc4fc4e49cfd607431f22675e1b611129a90239f34822",
    _PYTHON + "trimesh/resources/schema/gltf2.schema.zip":
        "cbd1699297e47bbd439885c93b6807e57e3f830b3b2d706fc3a94488eb308ca8",
    _PYTHON + "trimesh/resources/templates/viewer.zip":
        "721bcbb60cff2988cedfe547592994ded740a345ba4090e17edde381930749c5",
}


def vendored_bytes(path, name):
    expected = VENDORED_ARCHIVES.get(name)
    require(expected is not None, f"remove nested archive {name}")
    # The largest pinned resource is under 174 KiB. Emit exactly the bytes checked.
    with path.open("rb") as stream:
        data = stream.read(256 * 1024)
        require(not stream.read(1) and hashlib.sha256(data).hexdigest() == expected,
                f"modified vendored archive {name}")
    return data


SOL_MEDIAN_RELEASE = "7d7de6e6710ae2e53964d19a20449f8de913d26b"


def export(root, output, *, research=None, bundle=None, reference=None, sol_median_release=None,
           ue_version=None, preserve_grader=False):
    check_link(Path(root))
    root, output = Path(root).resolve(), Path(output).resolve()
    require(not output.is_relative_to(root) and not output.exists(), "choose a new ZIP outside buyer package")
    files = {}

    def add(name, value):
        require(name.casefold() not in files, f"duplicate destination {name}")
        files[name.casefold()] = (name, value)

    for path in walk(root):
        rel = path.relative_to(root).as_posix()
        frozen = preserve_grader and rel.startswith(("tests/", "environment/inputs/", "solution/"))
        if not path.is_file():
            continue
        if not frozen and any(p.startswith(".") or p == "__pycache__" for p in path.relative_to(root).parts):
            continue
        if rel in ("task.toml", "tests/grader/grade.py", "README.md", "evidence/README.md", "CHANGES.md"):
            continue
        if (not frozen and path.name == "PUT-HERE.txt") or rel.startswith("evidence/records/reference/"):
            continue
        if rel not in ("instruction.md", "GDD.md") and not rel.startswith(("tests/", "environment/", "solution/", "evidence/")):
            continue
        check_environment_file(rel, path)
        data = path
        if path.suffix.lower() in (".zip", ".7z", ".rar", ".tar", ".tgz", ".gz"):
            data = vendored_bytes(path, rel)
        if not frozen and bundle and rel.startswith("environment/" + bundle[1].removeprefix("/workspace/") + "/"):
            continue
        require("runs" not in [part.lower() for part in path.relative_to(root).parts], f"private runs in {rel}")
        if rel == "GDD.md":
            rel = "evidence/GDD.md" if preserve_grader else "environment/inputs/assets/GDD.md"
        if frozen or path.suffix.lower() != ".pyc":
            add(rel, data)
    for name in ("instruction.md", "tests/test.bat", "tests/rubric.json"):
        require(name in files, f"missing {name}")
    source = tomllib.loads(read(root / "task.toml"))
    add("task.toml", manifest(source, research, bundle, ue_version, preserve_grader=preserve_grader))
    meta = source["metadata"]
    if bundle:
        prefix = "environment/" + bundle[1].removeprefix("/workspace/").casefold()
        require(not any(k == prefix or k.startswith(prefix + "/") for k in files), "bundle overlaps inline files")
    sol_path = root / "tests/grader/sol_items.json"
    sol_ids = json.loads(read(sol_path)) if sol_path.exists() else []
    require(isinstance(sol_ids, list), "invalid sol_items.json")
    if sol_ids:
        require(sol_median_release == SOL_MEDIAN_RELEASE,
                f"Sol requires --sol-median-release {SOL_MEDIAN_RELEASE} with verified signed sol_median support")
    if sol_ids and not preserve_grader:
        launcher = read(root / "tests/test.bat")
        require("HARBOR_JUDGE_REQUESTS_PATH" in launcher and "setlocal" in launcher,
                "update the kit launcher before exporting")
        files["tests/test.bat"] = ("tests/test.bat", launcher.replace(
            "setlocal", 'setlocal\nset "HARBOR_STAGE_C_BROKER=1"', 1))
    check_projects(files.values(), meta["ue_version"], ue_version)
    add("evidence/buyer_metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))
    version = meta["task_version"]
    for name in ("README.md", "evidence/README.md", "CHANGES.md"):
        content = read(root / name) if (root / name).is_file() else ""
        active = []
        for line in content.splitlines():
            if re.search(r"previous|historical|formerly|历史|旧版|上一版", line, re.I):
                continue
            if active and re.match(r"^#+\s+v?\d+\.\d+\.\d+", line) and version not in line:
                break
            active.append(line)
        versions = re.findall(r"(?im)(?:task_version|grader_version|version|版本|^#+)\s*[:= (]*v?(\d+\.\d+\.\d+)",
                              "\n".join(active))
        require(all(v == version for v in versions), f"conflicting version in {name}")
        add("evidence/CHANGES.md" if name == "CHANGES.md" else name, f"task_version = {version}\n\n{content}")
    grade = read(root / "tests/grader/grade.py")
    matches = re.findall(r"(?m)^GRADER_VERSION\s*=\s*(.+)$", grade)
    require(all(s.strip("\"' ") == version for s in matches), "conflicting GRADER_VERSION")
    if not preserve_grader and not matches:
        marker = 'if __name__ == "__main__":'
        code, guard, tail = grade.partition(marker)
        grade = code + f'\nGRADER_VERSION = "{version}"\n\n' + guard + tail
    add("tests/grader/grade.py", root / "tests/grader/grade.py" if preserve_grader else grade)
    rubric = json.loads(read(root / "tests/rubric.json"))
    check_compact(files, meta, rubric)
    indexed = {row["id"]: row for row in rubric}
    require(len(indexed) == len(rubric) and indexed, "rubric ids")
    prefix = "evidence/records/reference/"
    existing = root / prefix
    has_records = any(p.name != "PUT-HERE.txt" for p in existing.glob("*"))
    require(not (reference and has_records), "multiple references")
    if reference or has_records:
        for name, data in reference_files(Path(reference or existing), meta, indexed, root).items():
            add(prefix + name, data)
    require(len(files) <= 20000, "too many inline files")
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / "task.zip"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            total = 0
            for name, data in files.values():
                if isinstance(data, str):
                    data = data.encode()
                total += data.stat().st_size if isinstance(data, Path) else len(data)
                require(total <= MAX_PACKAGE_BYTES, "inline size exceeds 10 GiB")
                member = f"{meta['task_id']}/{name}"
                check_path(member)
                info = zipfile.ZipInfo(member)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                if isinstance(data, Path):
                    info.file_size = data.stat().st_size
                    with data.open("rb") as src, archive.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst)
                else:
                    archive.writestr(info, data)
        require(tmp.stat().st_size <= MAX_PACKAGE_BYTES, "ZIP exceeds 10 GiB")
        tmp.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--research", nargs=2, metavar=("APPROVED_ID", "REVISION"))
    parser.add_argument("--bundle", nargs=2, metavar=("SHA256", "MOUNT_PATH"))
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--ue-version", metavar="PATCH", help="Concrete UE5 patch for Lab, e.g. 5.8.4")
    parser.add_argument("--preserve-grader", action="store_true",
                        help="Copy frozen instructions, tests, inputs and solution without rewriting them.")
    parser.add_argument("--sol-median-release", choices=[SOL_MEDIAN_RELEASE],
                        help="Required for Sol tasks. Confirm target Lab runs the tested signed sol_median release.")
    try:
        export(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
