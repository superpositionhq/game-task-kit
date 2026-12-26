"""Synthetic records and loopback desk tests."""

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import jsonschema

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "task-from-game" / "review")
)
from desk import prepare, server
from records import read, record, save, validate
from review import load, seal

PLAYLIST = [{"evidence": "clip", "label": "A", "scene": "Cargo", "pts_us": [0, 30000]}]
H = "3" * 64


def sample(path, video=b"test video"):
    path.mkdir(parents=True)
    (path / "media").mkdir()
    entry = {
        "config_id": "sample",
        "model": "fixture",
        "harness": "codex",
        "harness_version": "1",
        "effort": "xhigh",
        "attempts": 1,
    }
    rows = [
        {
            "kind": "Profile",
            "id": "profile",
            "data": {
                "mode": "T2",
                "kit_sha256": H,
                "cycles": 1,
                "development": [entry],
                "smoke": [entry],
            },
        }
    ]

    def add(entity, key, **data):
        rows.append({"kind": entity, "id": key, "data": data})

    add(
        "TaskRevision",
        "task",
        parent_id=None,
        profile_sha256=None,
        messages_sha256=H,
        starter_sha256=H,
        inputs_sha256=H,
        requirement_ids=["support"],
        scenario_ids=["cargo"],
    )
    add(
        "PublicRequirement",
        "support",
        published_at="brief#1",
        statement="Cargo falls when unsupported.",
        introduced_in_task_revision="task",
    )
    add(
        "Scenario",
        "cargo",
        requirement_ids=["support"],
        initial_state="on pallet",
        target_role="cargo",
        preconditions=["supported"],
        allowed_actions=["move"],
        navigation_variations=["either side"],
        success=["falls"],
        protected_invariants=[],
        valid_variations=["slides"],
        failure_examples=["hovers"],
        required_evidence=["video"],
        control_ids=["dry"],
        regression_ids=["test"],
    )
    add(
        "Control",
        "dry",
        scenario_id="cargo",
        change="keep support",
        expected="stays",
        protected=[],
    )
    add(
        "RegressionTest",
        "test",
        scenario_id="cargo",
        control_ids=["dry"],
        finding_ids=["issue"],
        golden_evidence_ids=["clip"],
        expected="falls",
    )
    add(
        "Build",
        "game",
        task_revision="task",
        role="golden",
        attempt_id=None,
        source_sha256=H,
        artifact_sha256=H,
        toolchain_sha256=H,
    )
    add(
        "Opportunity",
        "drop",
        build_id="game",
        scenario_id="cargo",
        prerequisite_ids=[],
        observed_target="box",
        conditions="unsupported",
        state="observed",
        evidence_ids=["clip"],
    )
    name = hashlib.sha256(video).hexdigest()
    (path / "media" / name).write_bytes(video)
    add(
        "Evidence",
        "clip",
        build_id="game",
        opportunity_id="drop",
        kind="webm",
        bytes_sha256=name,
        clock_id="video",
        start_us=0,
        end_us=100000,
        recorder="capture",
        derived_from=[],
    )
    add(
        "Observation",
        "obs",
        origin="runtime",
        human_event_id=None,
        opportunity_id="drop",
        subject="box",
        phase="fall",
        property="height",
        direction="down",
        claim="falls",
        evidence_ids=["clip"],
        context="event",
    )
    add(
        "Finding",
        "issue",
        observation_ids=["obs"],
        public_requirement_id="support",
        introduced_in_task_revision="task",
        eligible_submission_revisions=["task"],
        scoring_eligible=True,
        discovered_utc="2026-01-01T00:00:00Z",
        severity="critical",
        affected_revisions=["task"],
        next_action="retest",
        verifier_item_id="item",
        golden_evidence_ids=["clip"],
        regression_ids=["test"],
    )
    add(
        "Verdict",
        "decision",
        finding_id="issue",
        reviewer="test",
        utc="2026-01-01T00:00:00Z",
        evidence_ids=["clip"],
        decision="verified",
        applicable=True,
        reason="observed",
        uncertainty="none",
        supersedes=None,
        successor_id=None,
        blocking=False,
    )
    add(
        "VerifierItem",
        "item",
        requirement_id="support",
        scenario_ids=["cargo"],
        control_ids=["dry"],
        predicate="loss of support precedes fall",
        weight=10,
        evidence_ids=["clip"],
        effect="credit",
    )
    add(
        "VerifierRevision",
        "v1",
        task_revision="task",
        grader_sha256=H,
        rubric_sha256=H,
        evidence_policy_sha256=H,
        item_ids=["item"],
        applicable_finding_ids=["issue"],
        approval_ids=["test"],
    )
    add(
        "Grade",
        "grade",
        task_revision="task",
        build_id="game",
        verifier_revision="v1",
        evidence_ids=["clip"],
        scored_finding_ids=["issue"],
        item_results_sha256=H,
        status="scored",
        reward=1,
    )
    (path / "draft.json").write_text(json.dumps(rows), encoding="utf-8")
    save(path / "playlist.json", PLAYLIST)
    return seal(path)


class TestStudy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "study"
        self.file = sample(self.root)
        self.rows, findings = load(self.file)
        self.assertEqual({"issue": "verified"}, findings)

    def altered(self, key, **changes):
        return [
            record(r["kind"], key, {**r["data"], **changes}) if r["id"] == key else r
            for r in self.rows
        ]

    def test_invalid_links(self):
        for key, changes in [
            ("decision", {"applicable": False}),
            ("decision", {"decision": "open"}),
            ("issue", {"eligible_submission_revisions": ["other"]}),
            ("issue", {"scoring_eligible": False, "eligible_submission_revisions": []}),
            ("drop", {"state": "opportunity_not_established"}),
            ("task", {"parent_id": "task"}),
            ("v1", {"applicable_finding_ids": []}),
            ("item", {"weight": -3}),
            ("clip", {"end_us": 1, "start_us": 2}),
            ("grade", {"status": "infra_failure"}),
        ]:
            with (
                self.subTest(key=key),
                self.assertRaises((ValueError, jsonschema.ValidationError)),
            ):
                validate(self.altered(key, **changes), self.root / "media")

    def test_tamper(self):
        self.assertEqual(self.file, seal(self.root))
        self.rows[0]["revision"] += 1
        with self.assertRaises(ValueError):
            validate(self.rows, self.root / "media")
        media = next((self.root / "media").iterdir())
        media.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            load(self.file)
        media.unlink()
        with self.assertRaises(ValueError):
            load(self.file)

    def test_session(self):
        state, append, _ = prepare(self.file, self.rows, PLAYLIST, "reader", False)
        self.assertIsNone(state()["scores"])
        self.assertNotIn("evidence", state()["clips"][0])
        note = {"clip": 0, "choice": "works", "at": 30000, "note": "falls"}
        first = append(note)
        edit = dict(note, supersedes=first["id"])
        append(edit)
        with self.assertRaises(ValueError):
            append(edit)
        with self.assertRaisesRegex(ValueError, "lock the blind"):
            prepare(self.file, self.rows, PLAYLIST, "reader", True)
        receipt = prepare(
            self.file, self.rows, PLAYLIST, "reader", False, finalize=True
        )
        self.assertEqual(read(receipt)["count"], 2)
        with self.assertRaises(ValueError):
            append(note)
        restored, readonly, _ = prepare(self.file, self.rows, PLAYLIST, "reader", True)
        self.assertEqual(restored()["events"], state()["events"])
        with self.assertRaises(ValueError):
            readonly(note)
        events = sorted((self.root / "journals").rglob("*.json"))
        events[0].write_text("{}")
        with self.assertRaises(ValueError):
            prepare(self.file, self.rows, PLAYLIST, "reader", False)

    def test_http(self):
        httpd, url = server(self.file, self.rows, PLAYLIST, "reader")
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        with urlopen(
            Request(url + "0", headers={"Range": "bytes=1-3"}), timeout=4
        ) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.read(), b"est")
        for req in [
            Request(url + "events", data=b"{}"),
            Request(url + "draft.json"),
            Request(url + "state", headers={"Host": "example.com"}),
        ]:
            with self.assertRaises(HTTPError) as result:
                urlopen(req, timeout=4)
            result.exception.close()

    def test_holdout(self):
        attempt = record(
            "Attempt",
            "a",
            {
                "task_revision": "task",
                "phase": "smoke",
                "config_id": "sample",
                "slot": 1,
                "actual_model": "test",
                "status": "returned",
                "handback_sha256": H,
                "receipt_ids": ["test"],
                "elapsed_ms": 1,
            },
        )
        rows = self.altered("game", role="candidate", attempt_id="a") + [attempt]
        with self.assertRaisesRegex(ValueError, "holdout"):
            prepare(self.file, rows, PLAYLIST, "reader", False)
        data = {r["id"]: r["data"] for r in self.rows}
        copy_build = record("Build", "copy", dict(data["game"]))
        for changes in ({}, {"derived_from": ["clip"], "bytes_sha256": H}):
            copied = record(
                "Evidence",
                "copy-clip",
                {**data["clip"], "build_id": "copy", "opportunity_id": None, **changes},
            )
            playlist = [{**PLAYLIST[0], "evidence": "copy-clip"}]
            with self.assertRaisesRegex(ValueError, "holdout"):
                prepare(
                    self.file, rows + [copy_build, copied], playlist, "reader", False
                )

    def test_unreached_event(self):
        data = {r["id"]: r["data"] for r in self.rows}
        first = record(
            "Opportunity",
            "pickup",
            {
                **data["drop"],
                "state": "prerequisite_failed",
                "evidence_ids": ["pickup-clip"],
            },
        )
        ev = record(
            "Evidence", "pickup-clip", {**data["clip"], "opportunity_id": "pickup"}
        )
        rows = self.altered("grade", evidence_ids=["pickup-clip"]) + [first, ev]
        with self.assertRaisesRegex(ValueError, "unresolved opportunity"):
            validate(rows, self.root / "media")

    def test_wrong_golden_scenario(self):
        data = {r["id"]: r["data"] for r in self.rows}
        extra = record("Scenario", "other", data["cargo"])
        task = record(
            "TaskRevision", "task", {**data["task"], "scenario_ids": ["cargo", "other"]}
        )
        rows = [
            r for r in self.altered("drop", scenario_id="other") if r["id"] != "task"
        ]
        with self.assertRaisesRegex(ValueError, "mismatched golden"):
            validate(rows + [extra, task], self.root / "media")

    def test_reopen_keeps_previous_snapshot(self):
        prior = next(row["data"] for row in self.rows if row["id"] == "decision")
        new = record(
            "Verdict",
            "again",
            {**prior, "decision": "disputed", "supersedes": "decision"},
        )
        with self.assertRaisesRegex(ValueError, "ineligible"):
            validate(self.rows + [new], self.root / "media")
        draft = [
            r for r in self.rows if r["kind"] not in ("Grade", "VerifierRevision")
        ] + [new]
        self.assertEqual(validate(draft, self.root / "media"), {"issue": "disputed"})
        self.assertEqual(load(self.file)[1], {"issue": "verified"})


if __name__ == "__main__":
    unittest.main()
