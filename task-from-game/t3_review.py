"""Private, author-side T3 review. Never evaluates the game or supplies a grade."""
import hashlib
import json
import tomllib

PLAN = "maintenance-review.json"
FIELDS = ("primary_focus", "starting_version", "finished_version", "entry_and_initial_state",
          "permitted_edits", "protected_behavior", "integration", "boundary_and_recovery",
          "clean_build_and_reopen", "evidence_index")
ROW_FIELDS = ("starter_observation", "reference_observation", "contrast_control")
EMPTY = {"", "-", "?", "n/a", "todo", "tbd", "fill"}


def inspect(task, draft, issues):
    root = task / "package"
    private = task / PLAN
    config = root / "task.toml"
    if not config.is_file():
        if private.exists():
            issues.append("Missing task.toml for existing maintenance review")
        return None
    meta = tomllib.loads(config.read_text(encoding="utf-8-sig")).get("metadata", {})
    if meta.get("development_type") != "T3":
        if private.exists():
            issues.append("Maintenance review exists but task type changed. Check the revision.")
        return None
    if meta.get("requirement_form") != "not_applicable":
        issues.append("T3 requires requirement_form = not_applicable")
    start = "environment/inputs/assets/starter/UEGame.uproject"
    if meta.get("starter_project") != start:
        issues.append("T3 starter_project must identify the editable starter in the kit")
    files = [start, "solution/project/UEGame.uproject", "instruction.md"]
    gdd = "environment/inputs/assets/GDD.md"
    if (root / gdd).exists():
        files.append(gdd)
    hashes = {}
    for name in files:
        p = root / name
        if not p.is_file() or not p.stat().st_size:
            issues.append(f"Missing T3 input or reference file {name}")
        else:
            hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    # Project descriptors alone cannot bind content. Record source revisions in the plan as well.
    old = json.loads(private.read_text(encoding="utf-8-sig")) if private.exists() else {}
    record = {k: old.get(k, "") for k in FIELDS}
    record["kind"] = old.get("kind", "")
    record["inputs"] = hashes
    record["decision"] = old.get("decision", "open") if old.get("inputs") == hashes else "open"
    missing = [k for k in FIELDS if not isinstance(record[k], str) or record[k].strip().lower() in EMPTY]
    if record["kind"] not in ("feature", "bugfix", "mesh_repair", "rig_repair"):
        missing.append("kind")
    if record["starting_version"] == record["finished_version"]:
        missing.append("distinct starting and finished snapshots")
    if missing or record["decision"] != "verified":
        record["decision"] = "open"
        issues.append(f"Complete {PLAN} and verify matched evidence. " + ", ".join(missing))
    if draft:
        tmp = private.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(private)
    return [hashes, record["kind"], record["starting_version"], record["finished_version"],
            record["primary_focus"], record["protected_behavior"], record["entry_and_initial_state"]]
