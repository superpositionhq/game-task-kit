"""Private regression evidence for maker decisions. Never execute project code here."""
import hashlib
import json
import math
import re


def fingerprint(stamps):
    """Bind the control run to the reviewed package and original decisions."""
    relevant = {k: v for k, v in stamps.items()
                if k.startswith("package/") or k == "maker-decisions.json"}
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()


def _text(value):
    return isinstance(value, str) and value.strip().lower() not in {"", "-", "?", "todo", "tbd", "n/a"}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _level(task, path, key, variant, row, stamp, stamps, load, digest):
    record = (task / path).resolve()
    if (not record.is_relative_to(task.resolve()) or record.is_relative_to((task / "package").resolve())
            or not record.is_file()):
        raise ValueError(f"{key} missing or nonprivate control record")
    stamps[record.relative_to(task.resolve()).as_posix()] = digest(record)
    data = load(record)
    if (data["fingerprint"] != stamp or data["decision"] != key or data["variant"] != variant
            or data["id"] != row["item"] or not _text(data.get("why"))):
        raise ValueError(f"{key} stale or mismatched control record")
    return data["level"]


def verify(task, rubric, stamps, load, digest):
    """Return issues without blocking private diagnostic runs or changing grades."""
    inventory = task / "maker-decisions.json"
    results = task / "maker-controls.json"
    lines = (task / "calibration.md").read_text(encoding="utf-8-sig").splitlines()
    declarations = [line.strip() for line in lines if line.strip().startswith("# Maker decisions ")]
    if declarations == ["# Maker decisions none"] and not inventory.exists() and not results.exists():
        return []
    if not inventory.is_file():
        return ["Missing maker decisions. Inventory prior comparisons or declare none in calibration.md."]
    stamps[inventory.name] = digest(inventory)
    decisions = load(inventory)
    if not isinstance(decisions, dict) or not decisions:
        return ["Expected a nonempty maker decision inventory"]
    expected = "# Maker decisions " + " ".join(sorted(decisions))
    issues = [] if declarations == [expected] else ["Check original maker decision IDs against calibration.md"]
    if not results.is_file():
        return issues + ["Missing maker-controls.json. Run paired controls on the current grader."]
    stamps[results.name] = digest(results)
    report = load(results)
    stamp = fingerprint(stamps)
    if report["fingerprint"] != stamp:
        return issues + ["Stale maker controls. Rerun paired controls against the current grader."]
    rows = report["controls"]
    if rows.keys() != decisions.keys():
        issues.append("Maker controls must cover every recorded decision exactly once")
    for key, decision in decisions.items():
        if not re.fullmatch(r"L[0-9]+", key) or not all(_text(decision.get(k)) for k in
                ("source", "requirement", "context", "units", "accepted", "rejected")):
            issues.append(f"{key} needs the original decision, units, scenario and source")
        if decision.get("accepted") == decision.get("rejected"):
            issues.append(f"{key} needs distinct comparisons")
        if key not in rows:
            continue
        row = rows[key]
        item = rubric.get(row.get("item"))
        if not item or item["weight"] <= 0:
            issues.append(f"{key} needs a current positive outcome")
            continue
        if not _text(row.get("check")) or not _text(row.get("evidence")):
            issues.append(f"{key} cite the scoring function and recorded evidence")
        allowed = (0, 1) if item["type"] == "binary" else (0, .25, .5, .75, 1)
        good, bad = (_level(task, row[side], key, decision[side], row, stamp, stamps, load, digest)
                     for side in ("accepted", "rejected"))
        if not all(_number(v) and v in allowed for v in (good, bad)) or good <= bad:
            issues.append(f"{key} real item credit must distinguish accepted from rejected")
        # Published experience, private calibrated boundary. A behavioral proxy cannot replace it.
        if decision.get("units") == "qualitative" and not any(
                name in decision for name in ("accepted_value", "rejected_value", "pass_mark")):
            continue
        mark = decision.get("pass_mark")
        if not _number(mark):
            issues.append(f"{key} missing original numeric tolerance")
        elif not _number(row.get("pass_mark")) or not math.isclose(
                row["pass_mark"], mark, rel_tol=1e-9, abs_tol=1e-12):
            issues.append(f"{key} active checker differs from original tolerance")
        if row.get("units") != decision.get("units"):
            issues.append(f"{key} changed units")
    return issues
