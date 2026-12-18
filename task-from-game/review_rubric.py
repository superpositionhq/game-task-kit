"""Author-side review of independent outcomes and grading scales. Never edits the rubric."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from template.tests.grader.visual_judge import budget

LEVELS = {"0", "0.25", "0.5", "0.75", "1"}
JOIN = re.compile(r"[,;/；、]|\b(and|also|plus|as well as|then|while|both)\b|和|以及|并且", re.I)
QUALITY = re.compile(r"readab|legib|smooth|weight(ed)?\b|realist|natur|clarity|grounded|articulat|"
                     r"detail|fluid|aesthetic|quality|transition|convinc|consisten|expressive|清晰|质量|流畅", re.I)


def clean(value):
    return " ".join(value.lower().split()) if isinstance(value, str) else ""


FIELDS = ("outcome", "independence", "scale_reason", "evidence", "requirement",
          "scoring_rule", "missing_evidence")
EMPTY = {"", "todo", "tbd", "n/a", "?", "-"}


def review(task, draft=False):
    source = task / "package/tests/rubric.json"
    path = task / "rubric-review.json"
    rows = json.loads(source.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected rubric items")
    saved = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    current, issues, seen = {}, [], set()
    import t3_review
    context = t3_review.inspect(task, draft, issues)
    manifest = source.parent / "grader/sol_items.json"
    judged = set()
    if manifest.exists() or (source.parent / "grader/visual_judge.py").exists():
        try:
            judged, summary = budget(rows, manifest)
            if __name__ == "__main__":
                print(summary)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            issues.append(f"Sol budget: {exc}")
    for n, item in enumerate(rows, 1):
        key = item["id"]
        if key != f"R{n:02d}":
            raise ValueError(f"Check missing, duplicate or misordered ID at {key}")
        text = item["description"]
        mode = item["type"]
        flags = []
        if JOIN.search(text) or len(set(re.findall(r"\bD\d+\b", text))) > 1:
            flags.append("Test whether distinct outcomes can fail separately")
        if mode == "binary" and (item.get("criterion_type") == "Subjective" or QUALITY.search(text)):
            flags.append("Explain why partial performance is not a distinct observable level")
        if mode == "gradient":
            levels = item.get("levels", {})
            anchors = {clean(s) for s in levels.values()}
            if set(levels) != LEVELS or len(anchors) != 5 or "" in anchors:
                issues.append(f"{key} needs five distinct anchors")
        elif mode != "binary" or "levels" in item:
            issues.append(f"{key} invalid type or levels")
        stamp = hashlib.sha256(json.dumps([item, key in judged], sort_keys=True).encode()).hexdigest()
        entry = dict(stamp=stamp, description=text, scale=mode, flags=flags, outcome="",
                     independence="", scale_reason="", evidence="", decision="open",
                     requirement="", observations=[], scoring_rule="", missing_evidence="", partial_case="")
        prior = saved.get(key, {})
        if prior.get("stamp") == stamp:
            for field in (*FIELDS, "observations", "partial_case", "decision"):
                entry[field] = prior.get(field, entry[field])
        if context is not None:
            weight = item.get("weight")
            if type(weight) is not int or weight not in (10, 7, 3, -3, -7, -10):
                raise ValueError(f"{key} invalid T3 weight")
            entry["role"] = "requested change" if weight > 0 else "regression"
            entry["context"] = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
            for field in t3_review.ROW_FIELDS:
                entry[field] = prior.get(field, "") if prior.get("stamp") == stamp else ""
            if prior.get("context") != entry["context"] or prior.get("role") != entry["role"]:
                entry["decision"] = "open"
        current[key] = entry
        observations = entry["observations"]
        names = [clean(v) for v in observations] if isinstance(observations, list) else []
        missing = [field for field in FIELDS if clean(entry[field]) in EMPTY]
        if context is not None:
            missing.extend(k for k in t3_review.ROW_FIELDS if clean(entry[k]) in EMPTY)
            if clean(entry["starter_observation"]) == clean(entry["reference_observation"]) and weight > 0:
                missing.append("distinct evidence of the requested change")
        if not names or set(names) & EMPTY or len(set(names)) != len(names):
            missing.append("observations (distinct nonempty list)")
        if mode == "binary" and len(names) > 1 and clean(entry["partial_case"]) in EMPTY:
            missing.append("partial_case for multi-observation binary")
        if missing:
            entry["decision"] = "open"
        if entry["decision"] != "verified":
            issues.append(f"{key} review missing, stale or unresolved. " + " · ".join(missing + flags))
        outcome = clean(entry["outcome"])
        if outcome and outcome in seen:
            issues.append(f"{key} repeated outcome. Check for duplicate credit or penalty.")
        seen.add(outcome)
    if draft:
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(path)
    elif set(saved) != set(current):
        issues.append("Refresh rubric-review.json with --draft")
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path)
    parser.add_argument("--draft", action="store_true")
    args = parser.parse_args()
    try:
        problems = review(**vars(args))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"Rubric review stopped: {exc}\n")
    print("\n".join(problems) or "Review records complete. Verify the actual controls in the audit.")
    raise SystemExit(int(bool(problems)))
