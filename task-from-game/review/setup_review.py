"""Turn one editable review plan into an evidence graph."""

from pathlib import Path

from local_runner import tree
from records import file_digest, record, require, validate


def make_records(root, cfg, kit):
    entries = []
    imports = {}
    seen = set()
    for i, solver in enumerate(cfg["solvers"], 1):
        model = solver["model"]
        entries.append(
            {
                "config_id": f"solver-{i}",
                "model": model,
                "harness": "claude" if model.startswith("claude") else "codex",
                "harness_version": solver["harness_version"],
                "effort": "xhigh",
                "attempts": solver["attempts"],
            }
        )
        saved = solver["saved_runs"]
        require(
            isinstance(saved, list) and len(saved) <= solver["attempts"],
            "too many saved runs",
        )
        for j, name in enumerate(saved, 1):
            require(
                isinstance(name, str)
                and name
                and name.isascii()
                and all(c.isalnum() or c in "_-" for c in name)
                and name.lower() not in seen,
                "invalid or duplicate saved run",
            )
            seen.add(name.lower())
            imports[f"development-{i}-{j}"] = name

    require(type(cfg["fresh_check"]) is bool, "fresh_check must be true or false")
    profile = record(
        "Profile",
        "plan",
        {
            "mode": cfg["mode"],
            "kit_sha256": tree(kit.kit),
            "development": entries,
            "smoke": [{**entry, "attempts": 1} for entry in entries]
            if cfg["fresh_check"]
            else [],
            "cycles": cfg["cycles"],
        },
    )
    rows = [profile]
    ids = []
    for scene in cfg["scenes"].values():
        key = scene["id"]
        ids.append(key)
        rows.extend(
            [
                record(
                    "PublicRequirement",
                    "req-" + key,
                    {
                        "statement": scene["requirement"],
                        "published_at": scene["published_at"],
                        "introduced_in_task_revision": "task",
                    },
                ),
                record(
                    "Scenario",
                    key,
                    {
                        **{
                            k: scene[k]
                            for k in (
                                "initial_state",
                                "target_role",
                                "preconditions",
                                "allowed_actions",
                                "navigation_variations",
                                "success",
                                "protected_invariants",
                                "valid_variations",
                                "failure_examples",
                                "required_evidence",
                            )
                        },
                        "requirement_ids": ["req-" + key],
                        "control_ids": ["ctrl-" + key],
                        "regression_ids": ["test-" + key],
                    },
                ),
                record(
                    "Control",
                    "ctrl-" + key,
                    {
                        "scenario_id": key,
                        "change": scene["control_change"],
                        "expected": scene["control_expected"],
                        "protected": scene["protected_invariants"],
                    },
                ),
                record(
                    "RegressionTest",
                    "test-" + key,
                    {
                        "scenario_id": key,
                        "control_ids": ["ctrl-" + key],
                        "finding_ids": [],
                        "golden_evidence_ids": [],
                        "expected": scene["regression"],
                    },
                ),
            ]
        )
    rows.append(
        record(
            "TaskRevision",
            "task",
            {
                "parent_id": None,
                "profile_sha256": profile["content_sha256"],
                "messages_sha256": file_digest(kit.old / "instruction.md"),
                "inputs_sha256": tree(kit.old / "environment/inputs"),
                "starter_sha256": tree(Path(cfg["starter"])),
                "requirement_ids": ["req-" + key for key in ids],
                "scenario_ids": ids,
            },
        )
    )
    validate(rows, root / "media")
    return rows, imports
