"""Local development queue. Plans are private, trusted author inputs, never model outputs."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parent
GRADER = ROOT / "template/tests/grader"
sys.path[:0] = [str(ROOT / "author"), str(GRADER), str(GRADER / "shared/win_engine")]
import build_cache as cache
import events
import job_slots
import offscreen_probe
import probes


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    tmp = path.with_name("." + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data, allow_nan=False, indent=2), encoding="utf-8")
    for n in range(10):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if n == 9:
                raise
            time.sleep(.1)


def plan_steps(plan):
    steps = plan["steps"]
    names = set()
    if not steps:
        raise ValueError("Empty plan")
    for step in steps:
        name = step["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name) or name.casefold() in names:
            raise ValueError("Invalid or repeated step name")
        if step["kind"] not in {"build", "headless", "render", "shots", "extract", "measure", "audit"}:
            raise ValueError("Unsupported local step")
        names.add(name.casefold())
    return steps


def headless(exe, folder, inputs, seconds, fps, seed, options, timeout):
    args = offscreen_probe.command(exe, folder, inputs, seconds, fps, seed, options)
    args = [x for x in args if x not in {"-DumpMovie", "-dx12", "-RenderOffscreen", "-windowed"}]
    args.append("-nullrhi")
    write(folder / "launch.json", args)
    subprocess.run(args, cwd=exe.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True,
                   timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    data = events.rows(folder / "status.jsonl")
    if abs(data[-1]["time"]-seconds) > 1/fps+.001:
        raise ValueError("Incomplete headless replay")
    return {"rows": len(data), "duration": seconds}


def execute(step, out, base, done, report):
    def path(value):
        if value.startswith("@"):
            name, _, rel = value[1:].partition("/")
            root = Path(done[name]["folder"])
            target = (root / rel).resolve()
            if not target.is_relative_to(root):
                raise ValueError("Reference left its step folder")
            return target
        return (base / value).resolve()

    kind = step["kind"]
    if kind == "build":
        if step.get("engine"):
            engine = path(step["engine"])
        else:
            from find_engine import find_engine
            root = find_engine()
            if not root:
                raise RuntimeError("No UE installation found")
            engine = Path(root)
        return cache.prepare(path(step["project"]), engine, path(step["cache"]), out / "build",
                             step.get("instrument", False), step["toolchain"], report)
    if kind in ("render", "headless", "shots"):
        if "build" in step:
            built = done[step["build"]]["result"]
            if kind == "shots" and not built["instrument"]:
                raise ValueError("Sparse shots need a private instrumented build")
            exe = Path(built["exe"])
        elif kind != "shots":
            exe = path(step["exe"])
        else:
            raise ValueError("Use a private build for sparse shots")
        inputs = path(step["inputs"])
        args = (exe, out / "play", inputs, step["seconds"], step["fps"], step["seed"], step.get("options", []))
        timeout = step.get("timeout", 600)
        if not 1 <= timeout <= 3600:
            raise ValueError("Invalid timeout")
        if kind == "render":
            offscreen_probe.probe(*args, timeout, step.get("keep_frames", False), report=report)
            return read(out / "play/probe.json")
        with job_slots.slot("headless" if kind == "headless" else "render", timeout=7200, report=report):
            if kind == "headless":
                (out / "play").mkdir()
                return headless(*args, timeout)
            return events.capture(*args, step["events"], timeout)
    if kind == "extract":
        with job_slots.slot("headless", timeout=7200, report=report):
            return events.extract(path(step["video"]), path(step["status"]), out / "images",
                                  step["events"], step["fps"], step["offset"])
    if kind == "measure":
        data = events.rows(path(step["status"]))
        if not step["queries"]:
            raise ValueError("No measurements requested")
        return {k: probes.evaluate(data, q) for k, q in step["queries"].items()}
    if kind == "audit":
        def values(series):
            result = []
            for value in series:
                if isinstance(value, str) and value.startswith("@"):
                    name, key = value[1:].split("/", 1)
                    value = probes.field(done[name]["result"], key)
                result.append(value)
            return result
        if not step["checks"]:
            raise ValueError("No thresholds to review")
        return {k: probes.stability(values(v["positive"]), values(v["negative"]), v["threshold"],
                                    v.get("direction", "ge"), v.get("resolution", 0))
                for k, v in step["checks"].items()}
    raise ValueError(kind)


def identity(folder):
    return "worker-" + cache.signature(os.path.normcase(str(folder.resolve())))[:32]


def run(folder):
    with job_slots.lock(identity(folder)) as acquired:
        if not acquired:
            raise RuntimeError("Worker already active for this output")
        spec = read(folder / "plan.json")
        steps = plan_steps(spec["plan"])
        base = Path(spec["base"])
        progress = folder / "progress.json"
        status = read(progress)
        status.update(pid=os.getpid(), total=len(steps))
        done = {}
        failures = []
        incomplete = False

        def report(state, detail):
            status.update(state=state, detail=detail, updated=time.time(), completed=list(done), failed=list(failures))
            write(progress, status)
            print(time.strftime("%Y-%m-%d %H:%M:%S"), status.get("step"), state, detail, flush=True)

        if cache.signature(spec) != status["plan_hash"]:
            report("failed", "Frozen plan changed. Start a new job")
            return 2
        for step in steps:
            name = step["name"]
            status["step"] = name
            record = folder / (name + ".done.json")
            if record.exists():
                entry = read(record)
                saved = Path(entry["folder"]) / "result.json"
                if not saved.is_file() or cache.sha(saved) != entry["sha256"]:
                    report("failed", "Changed result for " + name + ". Start a new job")
                    return 2
                done[name] = dict(folder=entry["folder"], result=read(saved))
                if step["kind"] == "audit" and any(v["verdict"] != "stable" for v in done[name]["result"].values()):
                    incomplete = True
                continue
            out = folder / (name + "-" + uuid.uuid4().hex[:8])
            out.mkdir()
            start = time.monotonic()
            report("running", step["kind"])
            try:
                data = execute(step, out, base, done, report)
                write(out / "result.json", data)
                if step["kind"] == "audit" and any(v["verdict"] != "stable" for v in data.values()):
                    incomplete = True
                entry = dict(folder=str(out), sha256=cache.sha(out / "result.json"),
                             seconds=round(time.monotonic()-start, 3))
                write(record, entry)
                done[name] = dict(folder=str(out), result=data)
                report("running", "saved " + name)
            except Exception as exc:
                traceback.print_exc()
                failures.append(name)
                report("running", f"{name} failed: {exc}")
        status["step"] = None
        if failures:
            report("failed", "See worker.log. Resume to retry unfinished steps")
            return 2
        if incomplete:
            report("review", "Fragile or incorrect boundary. Review audit results before locking")
            return 3
        report("finished", "All steps complete")
        return 0


def launch(folder, script=__file__, action="worker"):
    with (folder / "worker.log").open("ab", buffering=0) as log:
        kwargs = {"start_new_session": True}
        if os.name == "nt":
            kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP |
                      subprocess.BELOW_NORMAL_PRIORITY_CLASS}
        proc = subprocess.Popen([sys.executable, "-u", "-X", "utf8", str(Path(script).resolve()),
                                 action, str(folder)], cwd=folder, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, close_fds=True, **kwargs)
    print(json.dumps({"pid": proc.pid, "job": str(folder)}))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["start", "resume", "status", "worker", "run"])
    p.add_argument("folder", type=Path)
    p.add_argument("--plan", type=Path)
    args = p.parse_args()
    folder = args.folder.resolve()
    if args.action in ("start", "run"):
        if not args.plan:
            p.error("Specify --plan")
        spec = dict(plan=read(args.plan), base=str(args.plan.resolve().parent))
        steps = plan_steps(spec["plan"])
        for step in steps:
            if step["kind"] == "build" and folder.is_relative_to((args.plan.parent / step["project"]).resolve()):
                p.error("Use an output folder outside the source project")
        folder.mkdir(parents=True)
        write(folder / "plan.json", spec)
        write(folder / "progress.json", dict(state="queued", updated=time.time(), plan_hash=cache.signature(spec),
                                              total=len(steps), completed=[], failed=[]))
    if args.action in ("worker", "run"):
        return run(folder)
    if args.action == "status":
        data = read(folder / "progress.json")
        with job_slots.lock(identity(folder)) as free:
            data["worker_active"] = not free
            if free and data["state"] in ("waiting", "running"):
                data["state"] = "interrupted"
        print(json.dumps(data, indent=2))
        return 0
    if args.action == "resume":
        with job_slots.lock(identity(folder)) as free:
            if not free or read(folder / "progress.json")["state"] in ("finished", "review"):
                p.error("Job is active or already complete")
    launch(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
