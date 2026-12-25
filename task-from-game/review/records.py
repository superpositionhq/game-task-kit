"""Validate review records and the evidence they reference."""

import hashlib
import json
from graphlib import TopologicalSorter
from pathlib import Path

import jsonschema
import rfc8785

ASSETS = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(items):
    result = dict(items)
    require(len(items) == len(result), "duplicate JSON key")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def digest(value):
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


SCHEMA = read(ASSETS / "records.schema.json")
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)


def record(kind, key, data, revision=1):
    row = {
        "kind": kind,
        "id": key,
        "data": data,
        "revision": revision,
        "schema_version": "1.0.0",
    }
    row["content_sha256"] = digest(row)
    VALIDATOR.validate(row)
    return row


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def index(rows):
    result = {}
    for row in rows:
        VALIDATOR.validate(row)
        key = row["id"]
        require(key not in result, f"duplicate record {key}")
        require(
            digest({k: v for k, v in row.items() if k != "content_sha256"})
            == row["content_sha256"],
            f"changed record {key}",
        )
        result[key] = row
    return result


# IDs such as actor names, external receipts, approvals and clocks live outside the graph.
LINKS = {
    "requirement_ids": "PublicRequirement",
    "requirement_id": "PublicRequirement",
    "public_requirement_id": "PublicRequirement",
    "introduced_in_task_revision": "TaskRevision",
    "parent_id": "TaskRevision",
    "task_revision": "TaskRevision",
    "eligible_submission_revisions": "TaskRevision",
    "affected_revisions": "TaskRevision",
    "scenario_ids": "Scenario",
    "scenario_id": "Scenario",
    "control_ids": "Control",
    "attempt_id": "Attempt",
    "build_id": "Build",
    "opportunity_id": "Opportunity",
    "prerequisite_ids": "Opportunity",
    "evidence_ids": "Evidence",
    "derived_from": "Evidence",
    "golden_evidence_ids": "Evidence",
    "human_event_id": "HumanEvent",
    "observation_ids": "Observation",
    "verifier_item_id": "VerifierItem",
    "finding_id": "Finding",
    "finding_ids": "Finding",
    "successor_id": "Finding",
    "applicable_finding_ids": "Finding",
    "scored_finding_ids": "Finding",
    "regression_ids": "RegressionTest",
    "item_ids": "VerifierItem",
    "verifier_revision": "VerifierRevision",
}


def validate(rows, media):
    graph = index(rows)
    data = {k: v["data"] for k, v in graph.items()}

    def keys(kind):
        return [k for k in graph if graph[k]["kind"] == kind]

    profiles = {graph[k]["content_sha256"]: data[k] for k in keys("Profile")}
    require(keys("TaskRevision"), "missing task revision")
    for key, row in graph.items():
        for field, value in data[key].items():
            target = row["kind"] if field == "supersedes" else LINKS.get(field)
            if target and value is not None:
                for ref in value if isinstance(value, list) else [value]:
                    require(
                        graph.get(ref, {}).get("kind") == target,
                        f"{key}.{field} -> {ref}",
                    )
    for kind, field in (
        ("Opportunity", "prerequisite_ids"),
        ("Evidence", "derived_from"),
        ("Verdict", "supersedes"),
        ("HumanEvent", "supersedes"),
    ):
        deps = TopologicalSorter()
        for node in keys(kind):
            value = data[node][field]
            if value:
                deps.add(node, *(value if isinstance(value, list) else [value]))
        deps.prepare()
    for task in keys("TaskRevision"):
        require(data[task]["profile_sha256"] in profiles, f"{task}: unresolved profile")
        visited = set()
        parent = task
        while parent:
            require(parent not in visited, "cyclic task ancestry")
            visited.add(parent)
            parent = data[parent]["parent_id"]
        for req in data[task]["requirement_ids"]:
            require(
                data[req]["introduced_in_task_revision"] in visited,
                "future requirement",
            )
        for scenario in data[task]["scenario_ids"]:
            require(
                set(data[scenario]["requirement_ids"])
                <= set(data[task]["requirement_ids"]),
                f"{scenario}: unpublished requirement",
            )

    slots = set()
    for key in keys("Attempt"):
        row = data[key]
        profile = profiles[data[row["task_revision"]]["profile_sha256"]]
        choices = [
            c for c in profile[row["phase"]] if c["config_id"] == row["config_id"]
        ]
        slot = (row["task_revision"], row["phase"], row["config_id"], row["slot"])
        require(
            len(choices) == 1
            and row["slot"] <= choices[0]["attempts"]
            and slot not in slots,
            f"{key}: duplicate or undeclared attempt",
        )
        slots.add(slot)
    for key in keys("Build"):
        build = data[key]
        if build["attempt_id"]:
            attempt = data[build["attempt_id"]]
            require(
                attempt["task_revision"] == build["task_revision"]
                and attempt["handback_sha256"] == build["source_sha256"],
                f"{key}: wrong handback",
            )
        else:
            require(build["role"] != "candidate", "candidate lacks attempt")
    for key in keys("Opportunity"):
        opp = data[key]
        task = data[data[opp["build_id"]]["task_revision"]]
        require(opp["scenario_id"] in task["scenario_ids"], f"{key}: wrong scenario")
        for prior in opp["prerequisite_ids"]:
            require(
                data[prior]["build_id"] == opp["build_id"] and prior != key,
                f"{key}: wrong prerequisite",
            )
            if opp["state"] == "observed":
                require(
                    data[prior]["state"] == "observed",
                    f"{key}: unresolved prerequisite",
                )
        for item in opp["evidence_ids"]:
            require(data[item]["opportunity_id"] == key, f"{key}: wrong evidence")
    for key in keys("Evidence"):
        ev = data[key]
        if ev["opportunity_id"]:
            require(
                data[ev["opportunity_id"]]["build_id"] == ev["build_id"], "wrong build"
            )
        if ev["start_us"] is not None or ev["end_us"] is not None:
            require(
                None not in (ev["start_us"], ev["end_us"], ev["clock_id"])
                and ev["start_us"] <= ev["end_us"],
                f"{key}: invalid interval",
            )
        path = media / ev["bytes_sha256"]
        require(
            path.is_file() and not path.is_symlink() and file_digest(path) == path.name,
            f"{key}: missing or changed evidence",
        )
    for key in keys("Observation"):
        obs = data[key]
        if obs["context"] == "event":
            require(
                all(
                    data[e]["opportunity_id"] == obs["opportunity_id"]
                    for e in obs["evidence_ids"]
                ),
                "observation evidence mismatch",
            )
        if obs["origin"] == "human":
            require(
                set(obs["evidence_ids"])
                <= set(data[obs["human_event_id"]]["evidence_ids"]),
                "unbound human observation",
            )

    latest = {}
    replaced = set()
    for key in keys("Verdict"):
        verdict = data[key]
        old = verdict["supersedes"]
        if old:
            require(
                data[old]["finding_id"] == verdict["finding_id"],
                "wrong verdict history",
            )
            replaced.add(old)
    for key in keys("Verdict"):
        if key not in replaced:
            fid = data[key]["finding_id"]
            require(fid not in latest, f"{fid}: competing active verdicts")
            latest[fid] = data[key]
    for key in keys("VerifierRevision"):
        verifier = data[key]
        task = verifier["task_revision"]
        for item in verifier["item_ids"]:
            require(
                data[item]["requirement_id"] in data[task]["requirement_ids"]
                and set(data[item]["scenario_ids"]) <= set(data[task]["scenario_ids"])
                and all(
                    data[item]["requirement_id"] in data[s]["requirement_ids"]
                    for s in data[item]["scenario_ids"]
                ),
                f"{item}: no public requirement",
            )
        for fid in verifier["applicable_finding_ids"]:
            f = data[fid]
            req, item = f["public_requirement_id"], f["verifier_item_id"]
            v = latest.get(fid, {})
            require(
                f["scoring_eligible"]
                and task in f["eligible_submission_revisions"]
                and req in data[task]["requirement_ids"]
                and f["introduced_in_task_revision"]
                == data[req]["introduced_in_task_revision"]
                and item in verifier["item_ids"]
                and data[item]["requirement_id"] == req
                and v.get("applicable")
                and v.get("decision") in ("confirmed", "verified")
                and v.get("evidence_ids")
                and verifier["approval_ids"],
                f"{fid}: ineligible or unreviewed finding",
            )
            require(
                f["golden_evidence_ids"] and f["regression_ids"],
                f"{fid}: missing proof",
            )
            for ev in f["golden_evidence_ids"]:
                build = data[data[ev]["build_id"]]
                opp = data.get(data[ev]["opportunity_id"], {})
                require(
                    build["role"] == "golden"
                    and build["task_revision"] == task
                    and opp.get("state") == "observed"
                    and opp.get("scenario_id") in data[item]["scenario_ids"]
                    and ev in opp["evidence_ids"],
                    f"{fid}: mismatched golden evidence",
                )
            for test in f["regression_ids"]:
                require(
                    fid in data[test]["finding_ids"]
                    and data[test]["scenario_id"] in data[item]["scenario_ids"]
                    and set(data[test]["control_ids"]) <= set(data[item]["control_ids"])
                    and any(
                        data[data[ev]["opportunity_id"]]["scenario_id"]
                        == data[test]["scenario_id"]
                        for ev in f["golden_evidence_ids"]
                    )
                    and set(f["golden_evidence_ids"])
                    <= set(data[test]["golden_evidence_ids"]),
                    f"{fid}: wrong regression test",
                )
    for key in keys("Grade"):
        grade = data[key]
        verifier = data[grade["verifier_revision"]]
        require(
            verifier["task_revision"]
            == grade["task_revision"]
            == data[grade["build_id"]]["task_revision"],
            "grade revision mismatch",
        )
        require(
            set(grade["scored_finding_ids"]) <= set(verifier["applicable_finding_ids"]),
            "grade contains an ineligible finding",
        )
        for ev in grade["evidence_ids"]:
            require(
                data[ev]["build_id"] == grade["build_id"], "grade evidence mismatch"
            )
        if grade["status"] == "scored":
            for fid in grade["scored_finding_ids"]:
                item = data[data[fid]["verifier_item_id"]]
                require(
                    any(
                        data[ev]["opportunity_id"]
                        and data[data[ev]["opportunity_id"]]["state"] == "observed"
                        and ev in data[data[ev]["opportunity_id"]]["evidence_ids"]
                        and data[data[ev]["opportunity_id"]]["scenario_id"]
                        in item["scenario_ids"]
                        for ev in grade["evidence_ids"]
                    ),
                    f"{fid}: unresolved opportunity",
                )
    return {
        fid: latest.get(fid, {}).get("decision", "unreviewed")
        for fid in keys("Finding")
    }
