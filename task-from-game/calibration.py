"""Private authoring check. Never import task code, change scores or write into the package."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import maker_controls


SCORE_MARK_KEYS = (
    "tests/grader/checks.py",
    "tests/grader/probes.py",
    "tests/rubric.json",
    "tests/grader/sol_items.json",
    "tests/grader/visual_judge.py",
    "tests/grader/sol_client.py",
    "tests/grader/sol_policy.json",
)


def score_mark(stamps):
    """Match grade.py score_mark() across the same seven checker files."""
    hashes = [stamps["package/" + k] for k in SCORE_MARK_KEYS if "package/" + k in stamps]
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:16]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"Duplicate key in {path.name}")
        return result
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def indexed(items):
    by_id = {x["id"]: x for x in items}
    require(by_id and len(by_id) == len(items), "Missing or duplicate items")
    return by_id


def notes(path, audit=False):
    rows = {}
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [s.strip() for s in line.removeprefix("- ").split("|", 3)]
        where = f"{path.name}:{n}"
        require(len(parts) == 4 and all(p and p.lower() not in {"?", "todo", "tbd", "-"} for p in parts),
                f"{where} needs four completed fields")
        key, finding, decision, evidence = parts
        require(key not in rows and re.fullmatch(r"[A-Za-z][\w.-]*", key), f"{where} invalid or repeated ID")
        choices = {"fixed", "immaterial", "open"} if audit else {"acceptable", "defect", "unclear", "outside"}
        require(decision in choices, f"{where} unknown decision {decision}")
        rows[key] = [finding, decision, evidence]
    require(rows, f"No observations in {path.name}")
    return rows


def sources(task):
    package = task / "package"
    tests = package / "tests"
    grader = tests / "grader"
    tables = [task / "calibration.md", task / "audit.md"]
    feedback, audit = notes(tables[0]), notes(tables[1], True)
    rubric = indexed(load(tests / "rubric.json"))
    files = tables + [package / "instruction.md", tests / "rubric.json", grader / "checks.py", grader / "grade.py"]
    files += [p for p in grader.rglob("*") if p.is_file()
              and not {"shared", "__pycache__"}.intersection(p.relative_to(grader).parts)]
    files += [p for p in (package / "environment/inputs").rglob("*") if p.name.lower() == "gdd.md"]
    stamps = {p.relative_to(task).as_posix(): digest(p) for p in set(files)}
    return feedback, audit, rubric, stamps


def reconcile(task, score=None, review=None, draft=False, diagnostic=False):
    feedback, audit, rubric, stamps = sources(task)
    issues = [f"Open audit {key}" for key, row in audit.items() if row[1] == "open"]
    if not diagnostic:
        issues.extend(maker_controls.verify(task, rubric, stamps, load, digest))
    if not diagnostic:
        comparisons = {k: row for k, row in feedback.items() if re.fullmatch(r"C\d+", k)}
        if not any(row[1] != "outside" for row in comparisons.values()):
            issues.append("Missing Stage 3 comparison in calibration.md")
        for key, (_, _, detail) in comparisons.items():
            match = re.fullmatch(r"Reference=(.*?)\s+Attempt=(.*?)\s+Expect=(.*)", detail)
            if not match or any(x.strip().lower() in {"", "-", "?", "todo", "tbd", "n/a"}
                                for x in match.groups()):
                issues.append(f"{key} needs Reference=, Attempt= and Expect= evidence")
    design = task / "rubric-review.json"
    if design.exists():
        import review_rubric
        issues.extend(review_rubric.review(task))
        stamps[design.name] = digest(design)
        for document in (task / "maintenance-review.json", task / "package/task.toml"):
            if document.exists():
                stamps[document.relative_to(task).as_posix()] = digest(document)
    elif not diagnostic:
        issues.append("Missing private rubric review. Run review_rubric.py --draft first.")
    if score is None:
        require(not (review or draft or diagnostic), "Specify --score and --review together")
        return issues
    require(review and review.resolve().is_relative_to(task.resolve())
            and not review.resolve().is_relative_to((task / "package").resolve()),
            "Keep --review under the private task folder, outside package")
    data = load(score)
    if diagnostic:
        issues.append("Diagnostic only. A formal score is required before sign-off.")
    else:
        require(score.name == "score.json" or re.fullmatch(r"rescore-\d{8}-\d{6}\.json", score.name),
                "Use a full score or rescore, never a quick estimate")
        mark = score_mark(stamps)
        require(isinstance(data, dict) and data.get("mark") == mark and "score" in data,
                "Score does not match this checker. Check --status or use --diagnostic for a private investigation.")
    actual = indexed(data["items"] if isinstance(data, dict) else data)
    require(actual.keys() == rubric.keys(), "Score IDs differ from rubric")
    stamps["result"] = digest(score)
    rows = {}
    for key, item in rubric.items():
        result = actual[key]
        allowed = (0, 1) if item["type"] == "binary" else (0, .25, .5, .75, 1)
        require(result["weight"] == item["weight"] and type(result["level"]) in (int, float)
                and result["level"] in allowed, f"{key} level or weight differs from rubric")
        rows[key] = dict(requirement=item["description"], weight=result["weight"], level=result["level"],
                         reason=result["why"], feedback=[], verdict="open", evidence="")
    if draft:
        with review.open("x", encoding="utf-8") as stream:
            json.dump(dict(sources=stamps, diagnostic=diagnostic, items=rows), stream, indent=2, sort_keys=True)
        return issues + [f"Draft saved to {review}. All {len(rows)} items await review."]
    saved = load(review)
    require(saved["sources"] == stamps and saved["diagnostic"] == diagnostic, "Stale review. Compare changes and draft a new file.")
    require(saved["items"].keys() == rows.keys(), "Review must cover each item exactly once")
    linked = set()
    for key, base in rows.items():
        row = saved["items"][key]
        require(all(row[k] == base[k] for k in ("requirement", "weight", "level", "reason")),
                f"{key} score evidence changed")
        refs = row["feedback"]
        require(isinstance(refs, list) and set(refs) <= feedback.keys(), f"{key} unknown feedback ID")
        linked.update(refs)
        evidence = row["evidence"].strip()
        if row["verdict"] not in {"supported", "resolved"} or evidence.lower() in {"", "-", "?", "todo", "tbd"}:
            issues.append(f"{key} {row['verdict']}: needs evidence or resolution")
        elif refs and row["verdict"] == "supported":
            # One observation can inform multiple independent verdicts.
            for ref in refs:
                decision = feedback[ref][1]
                paid = row["level"] if row["weight"] > 0 else 1 - row["level"]
                if decision == "unclear" or (decision == "defect" and paid == 1) or (decision == "acceptable" and paid == 0):
                    issues.append(f"{key} explain discrepancy with {ref} before marking resolved")
    for key in sorted(feedback.keys() - linked):
        if feedback[key][1] != "outside":
            issues.append(f"Unmapped feedback {key}")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--control-fingerprint", action="store_true",
                        help="Print the private input digest for a paired control run")
    args = parser.parse_args()
    fingerprint = vars(args).pop("control_fingerprint")
    try:
        if fingerprint:
            stamps = sources(args.task)[3]
            stamps["maker-decisions.json"] = digest(args.task / "maker-decisions.json")
            print(maker_controls.fingerprint(stamps))
            return 0
        issues = reconcile(**vars(args))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"Calibration check stopped: {exc}")
        return 2
    for issue in issues:
        print(issue)
    if not issues:
        print("Coverage and version checks passed. Verify the cited evidence and required controls.")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
