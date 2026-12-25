"""Save and verify local review snapshots."""

from records import digest, read, record, require, save, validate


def seal(folder):
    drafts = read(folder / "draft.json")
    rows = []
    for row in drafts:
        if row["kind"] == "TaskRevision" and row["data"].get("profile_sha256") is None:
            policies = [r for r in rows if r["kind"] == "Profile"]
            require(len(policies) == 1, "supply an exact profile digest")
            row["data"]["profile_sha256"] = policies[0]["content_sha256"]
        rows.append(record(row["kind"], row["id"], row["data"], row.get("revision", 1)))
    validate(rows, folder / "media")
    rows.sort(key=lambda row: row["id"])
    target = folder / (digest(rows) + ".json")
    if target.exists():
        require(read(target) == rows, "changed snapshot")
    else:
        save(target, rows)
    return target


def load(path):
    rows = read(path)
    require(digest(rows) == path.stem, "snapshot digest mismatch")
    findings = validate(rows, path.parent / "media")
    return rows, findings
