"""Score identity shared by the standalone grader and the kit exporter."""
import hashlib
import json


def score_mark(tests):
    """Keep the seven-file order. Only an absent Sol selection omits its digest."""
    grader = tests / "grader"
    selection = grader / "sol_items.json"
    hashes = []
    for path in (grader / "checks.py", grader / "probes.py", tests / "rubric.json", selection,
                 grader / "visual_judge.py", grader / "sol_client.py", grader / "sol_policy.json"):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            if path == selection and not path.is_symlink():
                continue
            raise
        hashes.append(hashlib.sha256(data).hexdigest())
    return hashlib.sha256(json.dumps(hashes).encode()).hexdigest()[:16]
