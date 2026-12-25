"""Local campaign stages. Each effect is reserved once and sealed before reuse."""

import concurrent.futures
import os
import secrets
import shutil
import time
from pathlib import Path

from archive import inspect_zip
from critique import review_pair
from desk import prepare
from local_runner import WindowsKit, copy, public, tree
from records import digest, file_digest, read, record, require, save, validate
from review import load
from setup_review import make_records


def slots(profile, phase):
    entries = profile[phase]
    for slot in range(1, 1 + max((c["attempts"] for c in entries), default=0)):
        for idx, entry in enumerate(entries, 1):
            if slot <= entry["attempts"]:
                yield f"{phase}-{idx}-{slot}", entry, slot


def check_condition(value, op, target):
    return {
        "eq": value == target,
        "lt": value < target,
        "gt": value > target,
        "gte": value >= target,
        "lte": value <= target,
    }[op]


def acceptable(reports):
    return bool(reports) and all(
        r["coverage_complete"]
        and r["game_ready"]
        and r["verifier_ready"]
        and not any(f["severity"] in ("critical", "unresolved") for f in r["findings"])
        for pair in reports
        for r in pair.values()
    )


class Campaign:
    def __init__(self, root, adapter=WindowsKit):
        self.root = root.resolve()
        self.cfg = c = read(self.root / "campaign.json")
        self.kit = adapter(c, self.root)
        self.old = self.kit.old
        require(
            not self.root.is_relative_to(self.kit.task)
            and not self.kit.task.is_relative_to(self.root),
            "separate the private and task roots",
        )
        require(
            c["campaign_id"].isascii() and c["campaign_id"].isalnum(),
            "unsafe campaign id",
        )
        self.rows, self.imports = make_records(self.root, c, self.kit)
        self.task = "task"
        data = {r["id"]: r["data"] for r in self.rows}
        self.task_data = data[self.task]
        self.policy = p = data["plan"]
        require(
            all(
                isinstance(c[k], str) and c[k].strip() for k in ("task_id", "reviewer")
            ),
            "resolve task ID and reviewer before approval",
        )
        self.initial_auto_qa = c.get("initial_auto_qa", False)
        require(type(self.initial_auto_qa) is bool, "initial_auto_qa must be a boolean")
        self.scenes = {rel: scene["id"] for rel, scene in c["scenes"].items()}
        require(
            self.scenes
            and set(self.scenes.values()) == set(self.task_data["scenario_ids"]),
            "map each scenario to an actual play",
        )
        for rel in self.scenes:
            require(
                not Path(rel).is_absolute()
                and not Path(rel).drive
                and ".." not in Path(rel).parts
                and rel.endswith((".mp4", ".webm")),
                "bad play path",
            )
        self.controls = c["controls"]
        self.starter = Path(c["starter"]).resolve()
        self.reference = self.old / "solution/project"
        self.jobs = self.root / "jobs"
        self.inputs = public(self.old)
        require(
            len(self.controls) >= 5
            and any(t["role"] == "alternative" for t in self.controls)
            and any(t["role"] == "defect" for t in self.controls),
            "provide independent controls",
        )
        require(
            all(
                t["role"] in ("alternative", "defect", "control")
                and t["operator"] in ("eq", "lt", "lte", "gt", "gte")
                and 0 <= t["target"] <= 1
                for t in self.controls
            ),
            "invalid control",
        )
        self.dev = list(slots(p, "development"))
        self.smoke = list(slots(p, "smoke"))
        self.cycles = p["cycles"]
        require(
            self.cycles >= 1
            and 1 <= c["workers"] <= 4
            and 2 <= c["frames"] <= 64
            and all(
                c[k] > 0
                for k in (
                    "solve_hours",
                    "grade_seconds",
                    "author_seconds",
                    "review_tokens",
                )
            )
            and c["minimum_free_gib"] >= 30,
            "invalid PC limits",
        )
        for _, entry, _ in self.dev + self.smoke:
            expected = "claude" if entry["model"].startswith("claude") else "codex"
            require(
                entry["harness"] == expected
                and entry["effort"] == "xhigh"
                and " " not in entry["model"],
                "use exact kit model IDs and xhigh effort",
            )
        self.saved = {
            key: tree(self.kit.task / "runs" / name)
            for key, name in self.imports.items()
        }
        self.pin = digest(
            [
                c,
                tree(self.old),
                p["kit_sha256"],
                self.saved,
                self.task_data,
                tree(self.kit.game),
                [tree(Path(t["path"])) for t in self.controls],
            ]
        )
        self.public_context = {
            "brief": (self.old / "instruction.md").read_text(encoding="utf8"),
            "requirements": [
                data[k]["statement"] for k in self.task_data["requirement_ids"]
            ],
        }

    def folder(self, key):
        return self.jobs / key / "out"

    def result(self, key):
        receipt = read(self.jobs / key / "done.json")
        require(
            receipt["campaign"] == self.pin
            and receipt["key"] == key
            and receipt["outputs"] == tree(self.folder(key))
            and receipt["result_sha256"] == digest(receipt["result"]),
            f"changed receipt or output {key}",
        )
        return receipt["result"]

    def once(self, key, inputs, fn):
        job = self.jobs / key
        request = digest([self.pin, key, inputs])
        if job.exists():
            require(
                (job / "done.json").exists(), f"unsettled {key}, reconcile before retry"
            )
            require(
                read(job / "done.json")["request"] == request,
                f"changed inputs to {key}",
            )
            return self.result(key)
        require(not (self.root / "STOP").exists(), "paused by STOP")
        job.mkdir(parents=True)
        save(
            job / "reserved.json",
            {"campaign": self.pin, "request": request, "started": time.time()},
        )
        out = job / "out"
        out.mkdir()
        result = fn(out)
        receipt = {
            "campaign": self.pin,
            "request": request,
            "key": key,
            "result": result,
            "result_sha256": digest(result),
            "outputs": tree(out),
        }
        save(job / "done.tmp", receipt)
        (job / "done.tmp").rename(job / "done.json")
        return result

    def solve(self, slot):
        name, entry, _ = slot
        require(public(self.old) == self.inputs, "changed solver inputs")
        if name in self.imports:
            source = self.kit.task / "runs" / self.imports[name]
            require(tree(source) == self.saved[name], "saved run changed")
            result = self.once(
                name, entry, lambda out: self.kit.reuse(out, entry, source)
            )
        else:
            result = self.once(
                name, entry, lambda out: self.kit.solve(out, entry, name)
            )
        require(public(self.old) == self.inputs, "solver changed inputs")
        return self.folder(name) / "project", result

    def grade(self, key, package, project, baseline=False):
        inputs = [tree(package), tree(project) if project else None, baseline]
        return self.once(
            key, inputs, lambda out: self.kit.grade(out, package, project, baseline)
        )

    def clip(self, key, rel):
        path = self.folder(key) / "artifacts/plays" / rel
        require(
            path.is_file() and path.stat().st_size > 0, f"missing video for {key}/{rel}"
        )
        return path

    def discover(self):
        # The authorized task and control proofs exist before discovery.
        runs = [("reference", None, self.reference, None)]
        if self.policy["mode"] == "T3":
            runs.append(("starter", None, self.starter, None))
        # Verify all saved returns before starting any new solver.
        saved = {s[0]: self.solve(s) for s in self.dev if s[0] in self.imports}
        for slot in self.dev:
            project, receipt = saved.get(slot[0]) or self.solve(slot)
            runs.append((slot[0], slot, project, receipt))
        rows = list(self.rows)
        playlist = []
        media = self.root / "media"
        media.mkdir(exist_ok=True)
        for name, slot, project, receipt in runs:
            key = "capture-" + name
            self.grade(key, self.old, project)
            fingerprint = tree(project)
            if slot:
                rows.append(
                    record(
                        "Attempt",
                        name,
                        {
                            "task_revision": self.task,
                            "phase": "development",
                            "config_id": slot[1]["config_id"],
                            "slot": slot[2],
                            "actual_model": None,
                            "status": "returned",
                            "handback_sha256": fingerprint,
                            "receipt_ids": [name + "/run.json"],
                            "elapsed_ms": receipt["elapsed_ms"],
                        },
                    )
                )
            build = "build-" + name
            rows.append(
                record(
                    "Build",
                    build,
                    {
                        "task_revision": self.task,
                        "role": "candidate" if slot else name,
                        "attempt_id": name if slot else None,
                        "source_sha256": fingerprint,
                        "artifact_sha256": tree(self.folder(key) / "artifacts"),
                        "toolchain_sha256": self.policy["kit_sha256"],
                    },
                )
            )
            for pos, (rel, scenario) in enumerate(self.scenes.items()):
                video = self.clip(key, rel)
                sha = file_digest(video)
                if not (media / sha).exists():
                    shutil.copyfile(video, media / sha)
                evidence = f"video-{name}-{pos}"
                opportunity = "op-" + evidence
                rows.append(
                    record(
                        "Opportunity",
                        opportunity,
                        {
                            "build_id": build,
                            "scenario_id": scenario,
                            "prerequisite_ids": [],
                            "observed_target": None,
                            "conditions": "Pending structured review",
                            "state": "inconclusive",
                            "evidence_ids": [evidence],
                        },
                    )
                )
                rows.append(
                    record(
                        "Evidence",
                        evidence,
                        {
                            "build_id": build,
                            "opportunity_id": opportunity,
                            "kind": video.suffix[1:],
                            "bytes_sha256": sha,
                            "clock_id": evidence,
                            "start_us": None,
                            "end_us": None,
                            "recorder": "kit",
                            "derived_from": [],
                        },
                    )
                )
                playlist.append(
                    {"scene": scenario, "evidence": evidence, "take": "original"}
                )
        validate(rows, media)
        snapshot = self.root / (digest(rows) + ".json")
        if not snapshot.exists():
            save(snapshot, rows)

        def freeze(out):
            secrets.SystemRandom().shuffle(playlist)
            labels = {}
            for item in playlist:
                build = item["evidence"].rsplit("-", 1)[0]
                item["label"] = labels.setdefault(build, "Run " + str(len(labels) + 1))
            save(out / "playlist.json", playlist)
            return {"snapshot": snapshot.name}

        return self.once("playlist", snapshot.name, freeze)

    def journal(self):
        snapshot = self.root / self.result("playlist")["snapshot"]
        rows, _ = load(snapshot)
        playlist = read(self.folder("playlist") / "playlist.json")
        reviewer = self.cfg["reviewer"]
        session = digest([snapshot.stem, playlist, reviewer])
        folder = self.root / "journals" / session
        prepare(snapshot, rows, playlist, reviewer, True)
        events = read(folder / "blind.lock")["events"]
        replaced = {e["data"]["supersedes"] for e in events}
        packets = {
            read(path)["event"]["id"]: read(path)["at_us"]
            for path in folder.glob("*.json")
        }
        active = [
            {
                "id": e["id"],
                "at_us": packets[e["id"]],
                "choice": e["data"]["choice"],
                "note": e["data"]["note"],
                "evidence": e["data"]["evidence_ids"][0],
            }
            for e in events
            if e["id"] not in replaced
        ]
        require(
            all(
                any(e["evidence"] == item["evidence"] for e in active)
                for item in playlist
                if item["evidence"].startswith("video-development-")
            ),
            "missing candidate review",
        )
        return active

    def scores(self):
        self.journal()
        matrix = (
            self.result("matrix")["rows"]
            if (self.jobs / "matrix/done.json").exists()
            else {}
        )
        builds = ["reference", *[name for name, _, _ in self.dev]]
        if self.policy["mode"] == "T3":
            builds.append("starter")
        results = {}
        for name in builds:
            old = self.result("capture-" + name)["score"]
            values = {"original": old}
            if name in matrix:
                values["revised"] = matrix[name]["new"]
            results["build-" + name] = [
                {"verifier": verifier, "reward": score, "status": "scored"}
                for verifier, score in values.items()
            ]
        return results

    def refinement_models(self):
        return {
            k: self.cfg.get(k) or os.environ.get("HARBOR_" + k.upper())
            for k in ("gpt", "gemini", "author_model")
        }

    def opinions(self, keys, checker=None, human=None):
        def one(args):
            key, i, rel, scene = args
            video = self.clip(key, rel)
            context = {**self.public_context, "scenario": self.cfg["scenes"][rel]}
            if checker:
                context.update(
                    human_observations=[
                        {k: v for k, v in e.items() if k != "evidence"}
                        for e in human
                        if e["evidence"].endswith("-" + str(i))
                    ],
                    rubric=read(checker / "rubric.json"),
                    predicate=(checker / "checks.py").read_text(encoding="utf8"),
                )
            result = self.once(
                f"review-{key}-{i}",
                [context, file_digest(video)],
                lambda out: review_pair(out, self.kit.config, video, context),
            )
            return {"source": key, "scene": scene, "opinions": result}

        jobs = [
            (key, i, rel, scene)
            for key in keys
            for i, (rel, scene) in enumerate(self.scenes.items())
        ]
        secrets.SystemRandom().shuffle(jobs)
        with concurrent.futures.ThreadPoolExecutor(self.cfg["workers"]) as pool:
            return sorted(pool.map(one, jobs), key=lambda r: (r["source"], r["scene"]))

    def refine(self):
        human = self.journal()
        keys = ["capture-reference", *["capture-" + slot[0] for slot in self.dev]]
        for key in keys:
            self.result(key)
        models = self.refinement_models()
        require(
            all(isinstance(v, str) and v.strip() for v in models.values()),
            "set the three model IDs for golden refinement",
        )
        self.kit.config = {**self.cfg, **models}
        blind = self.opinions(keys) if self.initial_auto_qa else []

        def seed(out):
            copy(self.reference, out / "project")
            for rel in ("tests/grader/checks.py", "tests/rubric.json"):
                shutil.copyfile(self.old / rel, out / Path(rel).name)
            return {}

        self.once("seed", self.inputs, seed)
        base = self.folder("seed")
        previous = []
        for cycle in range(1, self.cycles + 1):
            feedback = {
                "human": human,
                "independent": blind,
                "previous": previous,
                "links": {
                    f"video-{name}-{i}": [f"capture-{name}", scene]
                    for name, _, _ in self.dev
                    for i, scene in enumerate(self.scenes.values())
                },
            }
            key = f"golden-{cycle}"
            result = self.once(
                key,
                [tree(base), feedback],
                lambda out, base=base, feedback=feedback: self.kit.author(
                    out, base, feedback
                ),
            )
            base = self.folder(key)
            capture = "capture-" + key
            self.grade(capture, self.old, base / "project")
            reports = self.opinions([capture], base, human)
            ready = acceptable([r["opinions"] for r in reports])
            if ready or not result["changed"] or cycle == self.cycles:
                return self.once(
                    "proposal",
                    [key, reports],
                    lambda _, key=key, ready=ready, reports=reports: {
                        "revision": key,
                        "ready_for_human": ready,
                        "reviews": reports,
                    },
                )
            previous = reports
        raise ValueError("no authorized cycle")

    def proposal(self):
        selection = self.result("proposal")
        key = selection["revision"]
        self.result(key)
        return self.folder(key)

    def revised(self):
        base = self.proposal()

        def stage(out):
            # Never run newly authored verifier code in the refinement loop.
            dst = out / "package"
            replace = {
                "solution/project": base / "project",
                "tests/rubric.json": base / "rubric.json",
                "tests/grader/checks.py": base / "checks.py",
            }

            def ignore(parent, names):
                return [
                    name
                    for name in names
                    if (Path(parent) / name).relative_to(self.old).as_posix()
                    in (*replace, "evidence/records/reference")
                ]

            shutil.copytree(self.old, dst, ignore=ignore)
            for rel, source in replace.items():
                if source.is_dir():
                    copy(source, dst / rel)
                else:
                    shutil.copyfile(source, dst / rel)
            require(public(dst) == self.inputs, "revised public contract")
            return {"sha256": tree(dst)}

        self.once("revised", tree(base), stage)
        return self.folder("revised") / "package"

    def matrix(self):
        new = self.revised()
        golden = new / "solution/project"
        builds = {
            "reference": self.reference,
            "golden": golden,
            "starter": self.starter,
            "noop": None,
        }
        for name, _, _ in self.dev:
            self.result(name)
            builds[name] = self.folder(name) / "project"
        for idx, t in enumerate(self.controls):
            builds[f"control-{idx}"] = Path(t["path"])
        rows = {}
        failures = []
        for name, project in builds.items():
            row = {}
            for version, package in (("old", self.old), ("new", new)):
                key = f"matrix-{version}-{name}"
                if version == "old" and name in (
                    "reference",
                    *[s[0] for s in self.dev],
                ):
                    key = "capture-" + name
                result = self.grade(
                    key,
                    package,
                    project,
                    baseline=name == "starter" and version == "new",
                )
                row[version] = result["score"]
                row[version + "_items"] = result["items"]
            row["delta"] = round(row["new"] - row["old"], 8)
            rows[name] = row
        repeat = self.grade("proof-repeat", new, golden)
        if rows["golden"]["new"] != 1 or repeat["score"] != 1:
            failures.append("golden repeatability")
        for name in ("starter", "noop"):
            if rows[name]["new"] != 0:
                failures.append(name)
        # Publish only matched rows and keep private comparisons out of the reward.
        candidates = [rows[slot[0]] for slot in self.dev]
        means = {
            k: sum(row[k] for row in candidates) / len(candidates)
            for k in ("old", "new", "delta")
        }
        for idx, t in enumerate(self.controls):
            name = f"control-{idx}"
            if not check_condition(rows[name]["new"], t["operator"], t["target"]):
                failures.append(name)
        result = {
            "rows": rows,
            "candidate_means": means,
            "second_golden": repeat,
            "failed_controls": failures,
        }
        return self.once("matrix", result, lambda _: result)

    def smoke_and_export(self):
        matrix = self.result("matrix")
        require(not matrix["failed_controls"], "failed controls")
        new = self.revised()
        self.result("proof-repeat")
        scores = []
        for slot in self.smoke:
            project, _ = self.solve(slot)
            score = self.grade("fresh-" + slot[0], new, project)["score"]
            scores.append(score)
            require(0 < score < 0.7, "review the fresh score against Stage 5")

        def export(out):
            result = self.kit.export(out, new)
            inspect_zip(out / "task.zip", self.cfg["task_id"], new)
            return {**result, "smoke": scores}

        return self.once("export", [matrix, scores, tree(new)], export)

    def plan(self, stage):
        # Bind the local operator's explicit decision to the actual stage inputs.
        upstream = {
            "discover": lambda: None,
            "refine": self.journal,
            "matrix": lambda: [self.result("proposal"), tree(self.proposal())],
            "export": lambda: self.result("matrix"),
        }
        return {
            "stage": stage,
            "campaign": self.pin,
            "artifact": digest(upstream[stage]()),
            "reuse": self.imports,
            "planned_solver_runs": [
                key
                for key, _, _ in (
                    self.dev
                    if stage == "discover"
                    else self.smoke
                    if stage == "export"
                    else []
                )
                if key not in self.imports
            ],
            "review_uploads": (
                "Approved clips, frames, scenarios, brief, review notes and checker files go to OpenAI and Google. "
                "Codex works on a copy of the project and checker."
                if stage == "refine"
                else None
            ),
            "solvers": self.policy["development"],
            "cycles": self.cycles,
            "initial_auto_qa": self.initial_auto_qa,
            "refinement_models": self.refinement_models()
            if stage == "refine"
            else None,
            "reviewer": self.cfg["reviewer"],
            "development_slots": [k for k, _, _ in self.dev],
            "smoke_slots": [k for k, _, _ in self.smoke],
            "task": self.cfg["task_id"],
        }

    def execute(self, stage, approval):
        require(approval == digest(self.plan(stage)), "stale stage approval")
        self.jobs.mkdir(exist_ok=True)
        bound = self.root / "campaign.lock"
        if not bound.exists():
            save(bound, {"campaign": self.pin})
        require(read(bound)["campaign"] == self.pin, "changed frozen campaign")
        gate = self.root / (stage + ".approval.json")
        if not gate.exists():
            save(gate, {"digest": approval, "utc": time.time()})
        require(read(gate)["digest"] == approval, "stage inputs changed")
        return {
            "discover": self.discover,
            "refine": self.refine,
            "matrix": self.matrix,
            "export": self.smoke_and_export,
        }[stage]()
