"""Author-side review of precise quantities. Private decisions never go in the package."""
import argparse
import hashlib
import json
import re
from pathlib import Path

VALUE = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
UNITS = (r"(?:mm|cm|m|km|(?:centi|milli|kilo)?met(?:er|re)s?|units?|uu|px|pixels?|degrees?|"
         r"seconds?|milliseconds?|minutes?|hours?|ms|s|frames?|fps|hz|stamina|hp|health|damage)")
PRECISE = re.compile(
    rf"(?<!\w){VALUE}\s*[,;]\s*{VALUE}(?!\w)"
    rf"|(?<!\w){VALUE}[\s-]*(?:{UNITS}\b|[%°]|(?:per\b|/)\s*{UNITS}\b)"
    r"|\b(?:costs?|deals?|spend|restore|drain|damage|replenish)\b[^.!?\n]*?\b\d+"
    r"|(?<![\w.])\d*\.\d+\b", re.I)
VERSION = re.compile(r"\b(?:Unreal(?: Engine)?|UE|Blender|Python)\s*\d+(?:\.\d+)+", re.I)


def candidates(package):
    inputs = package / "environment" / "inputs"
    docs = [package / "instruction.md"]
    docs += sorted(p for p in inputs.rglob("*") if p.is_file() and p.name.lower() == "gdd.md")
    for path in docs:
        rel = path.relative_to(package).as_posix()
        content = path.read_text(encoding="utf-8-sig")
        section = ""
        for num, line in enumerate(content.splitlines(), 1):
            if line.startswith("#"):
                section = line.strip()
            for sentence in re.split(r"(?<=[.!?])\s+", line.strip()):
                if PRECISE.search(VERSION.sub("", sentence)):
                    key = hashlib.sha256("\n".join([rel, section, sentence]).encode()).hexdigest()
                    yield key, {"file": rel, "line": num, "text": sentence}


def check(task, draft=False):
    path = task / "number-review.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        if not isinstance(old, dict) or any(not isinstance(v, dict) for v in old.values()):
            raise ValueError("expected a JSON object of review entries")
        entries = {}
        for key, info in candidates(task / "package"):
            prior = old.get(key, {})
            entries[key] = dict(info, kind=prior.get("kind", ""), reason=prior.get("reason", ""))
        if draft:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(path)
            print(f"{len(entries)} candidate sentences. Edit kind and reason in {path}.")
            return True
    except (OSError, ValueError) as error:
        print(f"Cannot review the public text: {error}")
        return False
    pending = []
    for key, row in entries.items():
        reason = row["reason"]
        if (row["kind"] not in ("rule", "client", "interface") or
                not isinstance(reason, str) or reason.strip().lower() in ("", "todo", "fill", "tbd", "n/a") or
                old.get(key, {}).get("text") != row["text"]):
            pending.append(f"{row['file']}:{row['line']}")
    if pending:
        print("Run review_numbers.py --task <task folder> --draft, then review " +
              ", ".join(dict.fromkeys(pending)) + ". See SKILL.md stage 2.")
        return False
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--draft", action="store_true", help="refresh the private review, keeping unchanged decisions")
    args = parser.parse_args()
    raise SystemExit(0 if check(args.task, args.draft) else 2)
