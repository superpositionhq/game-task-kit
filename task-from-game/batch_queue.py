"""Durable local FIFO for independent private development plans."""
import argparse
import contextlib
import json
from pathlib import Path
import sys
import tempfile
import time
import traceback

import jobs
from jobs import cache, job_slots, read, write


def fingerprint(spec):
    base = Path(spec["base"])
    inputs = {}
    for step in jobs.plan_steps(spec["plan"]):
        for key in ("project", "inputs", "exe", "video", "status"):
            if key not in step or step[key].startswith("@"):
                continue
            path = (base / step[key]).resolve()
            if str(path) not in inputs:
                inputs[str(path)] = cache.tree(path, project=True) if key == "project" else cache.sha(path)
    kit = {p.name: cache.sha(p) for p in map(Path, (__file__, jobs.__file__, cache.__file__,
           jobs.events.__file__, jobs.probes.__file__, jobs.offscreen_probe.__file__, job_slots.__file__))}
    return cache.signature([spec, inputs, kit])


def enqueue(root, plan):
    spec = dict(plan=read(plan), base=str(plan.resolve().parent))
    for step in jobs.plan_steps(spec["plan"]):
        if step["kind"] == "build" and root.is_relative_to((plan.parent / step["project"]).resolve()):
            raise ValueError("Queue must be outside the project")
    digest = fingerprint(spec)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "job"
        stage.mkdir()
        write(stage / "plan.json", spec)
        write(stage / "progress.json", dict(state="queued", updated=time.time(), plan_hash=cache.signature(spec),
              total=len(spec["plan"]["steps"]), completed=[], failed=[]))
        for _ in range(200):
            with job_slots.lock("submit-" + jobs.identity(root)) as free:
                if free:
                    existing = sorted(root.glob("job-*"))
                    if any(p.name.endswith(digest[:24]) for p in existing):
                        raise ValueError("Already queued. Inspect status or use a fresh queue for a new trial")
                    seq = int(existing[-1].name.split("-")[1])+1 if existing else 1
                    write(stage / "inputs.json", digest)
                    dest = root / f"job-{seq:06d}-{digest[:24]}"
                    stage.rename(dest)
                    return dest
            time.sleep(.05)
        raise TimeoutError("Queue submission lock busy")


def pending(root):
    return [p for p in sorted(root.glob("job-*")) if not (p / "done.json").exists()]


def drain(root):
    # Release between requests. A contender during an empty scan must recheck
    # after release so a late enqueue can never miss the last worker.
    while True:
        with job_slots.lock(jobs.identity(root)) as free:
            if not free:
                if (root / "active.json").exists():
                    return
            else:
                (root / "active.json").unlink(missing_ok=True)
                todo = pending(root)
                if not todo or (root / "pause").exists():
                    return
                job = todo[0]
                started = time.time()
                write(root / "active.json", dict(job=job.name))
                with (job / "worker.log").open("a", encoding="utf8") as log, \
                        contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                    try:
                        if read(job / "inputs.json") != fingerprint(read(job / "plan.json")):
                            raise ValueError("Inputs or kit changed. Submit a new frozen plan")
                        jobs.run(job)
                        result = read(job / "progress.json")
                    except Exception as exc:
                        traceback.print_exc()
                        result = dict(state="failed", detail=str(exc))
                    write(job / "done.json", dict(result, started=started, ended=time.time()))
                (root / "active.json").unlink()
        if not free:
            time.sleep(.05)


def status(root):
    with job_slots.lock(jobs.identity(root)) as free:
        rows = {}
        for job in sorted(root.glob("job-*")):
            done = (job / "done.json").exists()
            row = read(job / ("done.json" if done else "progress.json"))
            if not done and free:
                row["state"] = "paused" if (root / "pause").exists() else "interrupted"
            elif not done and row["state"] in ("finished", "review", "failed"):
                row["state"] = "saving"
            rows[job.name] = row
    return rows


def wait(root, timeout):
    start = time.monotonic()
    while True:
        rows = status(root)
        states = {r["state"] for r in rows.values()}
        elapsed = time.monotonic()-start
        if states <= {"finished", "review", "failed"}:
            code = 2 if not rows or "failed" in states else 3 if "review" in states else 0
        elif "paused" in states or ("interrupted" in states and elapsed >= 5):
            code = 4
        elif timeout and elapsed >= timeout:
            code = 5
        else:
            time.sleep(.5)
            continue
        print(json.dumps(rows, indent=2))
        return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enqueue", "status", "pause", "resume", "wait", "drain"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--timeout", type=int, default=0)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action in ("enqueue", "pause"):
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        parser.error("Unknown queue")
    if args.action == "pause":
        (root / "pause").touch()
    elif args.action == "status":
        print(json.dumps(status(root), indent=2))
    elif args.action == "wait":
        return wait(root, args.timeout)
    elif args.action == "drain":
        drain(root)
    else:
        if args.action == "enqueue":
            if not args.plan:
                parser.error("Specify --plan")
            print(enqueue(root, args.plan))
            if (root / "pause").exists():
                return
        else:
            (root / "pause").unlink(missing_ok=True)
        jobs.launch(root, __file__, "drain")


if __name__ == "__main__":
    sys.exit(main())
