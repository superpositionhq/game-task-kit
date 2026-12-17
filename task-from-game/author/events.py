"""Sparse captures in private builds, or event frames extracted from a retained clip."""
import json
import math
import re
import struct
import subprocess
from pathlib import Path

import offscreen_probe as replay
import probes


def rows(path):
    return probes.timeline([json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line])


def rules(events):
    if not isinstance(events, dict) or not 1 <= len(events) <= 64:
        raise ValueError("Provide 1-64 named events")
    result = {}
    for name, raw in events.items():
        row = dict(op="eq", edge=False, after=0, until=1e9)
        row.update(raw)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name) or not re.fullmatch(r"[\w.]+", row["field"]):
            raise ValueError("Invalid event name or field")
        if set(row) != {"op", "edge", "after", "until", "field", "value"}:
            raise ValueError("Unexpected event fields")
        if type(row["edge"]) is not bool or not 0 <= probes.number(row["after"]) <= probes.number(row["until"]):
            raise ValueError("Invalid event window")
        if row["op"] not in ("eq", "ne", "lt", "le", "gt", "ge"):
            raise ValueError("Unknown event operator")
        if row["op"] not in ("eq", "ne") or not isinstance(row["value"], (str, bool)):
            probes.number(row["value"])
        result[name] = row
    return result


def validate_png(path):
    with path.open("rb") as f:
        head = f.read(24)
    if not head.startswith(b"\x89PNG\r\n\x1a\n") or head[16:24] != struct.pack(">II", 1200, 675):
        raise ValueError(f"Unexpected screenshot format or dimensions: {path}")
    decoded = subprocess.check_output([str(replay.BIN / "ffmpeg.exe"), "-nostdin", "-v", "error", "-xerror",
                                       "-i", str(path), "-frames:v", "1", "-pix_fmt", "rgb24",
                                       "-f", "rawvideo", "-"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                      timeout=60)
    if len(decoded) != 1200 * 675 * 3 or min(decoded) == max(decoded):
        raise ValueError("Blank or incomplete screenshot")
    return decoded


def finish(out, events, observations, shot):
    results = {}
    seen = set()
    for i, (name, rule) in enumerate(events.items()):
        t = probes.event_time(observations, rule)
        path = shot(i, t)
        if path not in seen:
            validate_png(path)
            seen.add(path)
        results[name] = dict(time=t, image=path.name)
    (out / "events.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def read_live(out, events):
    def shot(i, t):
        hit = (out / f"hit-{i:04d}.txt").read_text(encoding="utf-8-sig").strip()
        if not re.fullmatch(r"event-\d{4}\.png", hit):
            raise ValueError("Invalid event marker")
        return out / hit
    return finish(out, events, rows(out / "status.jsonl"), shot)


def capture(exe, out, inputs, seconds, fps, seed, options, events, timeout):
    events = rules(events)
    args = replay.command(exe, out, inputs, seconds, fps, seed, options)
    args.remove("-DumpMovie")
    args.append("-KitFrames=" + str(out))
    out.mkdir(parents=True)
    (out / "events.jsonl").write_text("".join(json.dumps(v) + "\n" for v in events.values()), encoding="utf-8")
    (out / "launch.json").write_text(json.dumps(args), encoding="utf-8")
    replay.render(args, out, timeout, 0)
    status = rows(out / "status.jsonl")
    if not math.isclose(status[-1]["time"], seconds, abs_tol=1/fps + .001):
        raise ValueError("Replay did not reach the requested duration")
    return read_live(out, events)


def extract(video, status, out, events, fps, offset):
    """Only fixed-rate replays with a known mapping. Never guess alignment on live desktop video."""
    events = rules(events)
    if not 0 < probes.number(fps) <= 240 or not isinstance(offset, int):
        raise ValueError("Supply fps and integer frame offset")
    out.mkdir(parents=True)
    def shot(i, t):
        index = round(t * fps) + offset
        if index < 0:
            raise ValueError("Event before clip")
        path = out / f"frame-{index:07d}.png"
        if not path.exists():
            subprocess.run([str(replay.BIN / "ffmpeg.exe"), "-nostdin", "-v", "error", "-xerror",
                            "-i", str(video), "-vf", f"select=eq(n\\,{index}),crop=1200:675:0:0:exact=1",
                            "-frames:v", "1", str(path)], timeout=120, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return path
    return finish(out, events, rows(status), shot)
