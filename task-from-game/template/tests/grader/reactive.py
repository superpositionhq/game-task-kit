"""Frozen per-play state machine. Only observations cross from the game to the policy."""
import json
import math
import operator
import re
import time


def publish(action):
    for attempt in range(20):
        try:
            return action()
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(.005)


OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}


def number(v):
    return type(v) in (int, float) and -1e12 <= v <= 1e12 and math.isfinite(v)


def unique_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Duplicate observation field")
    return row


class Route:
    """First matching rule wins. A frame with no match releases all controls."""
    def __init__(self, plan, folder):
        self.folder = folder
        self.frame = self.entered = 0
        self.state = "start"
        self.plan = plan
        self.error = None
        self.held = []
        if set(plan) != {"fps", "frames", "states"}:
            raise ValueError("Expected fps, frames and states")
        states = plan["states"]
        if (type(plan["frames"]) is not int or not 2 <= plan["frames"] <= 7200
                or type(plan["fps"]) is not int or not 1 <= plan["fps"] <= 120
                or not isinstance(states, dict) or "start" not in states
                or any(not isinstance(s, str) or not s or len(s) > 64 for s in states)):
            raise ValueError("Invalid reactive budget or initial state")
        for rules in states.values():
            if not isinstance(rules, list):
                raise ValueError("Expected ordered rules")
            for rule in rules:
                if (not isinstance(rule, dict) or set(rule) - {"when", "hold", "goto"}
                        or not isinstance(rule.get("when"), list) or rule.get("goto", "start") not in states
                        or not isinstance(rule.get("hold", []), list) or len(rule.get("hold", [])) > 64):
                    raise ValueError("Invalid transition")
                for key in rule.get("hold", []):
                    if not isinstance(key, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,47}", key):
                        raise ValueError("Invalid key")
                for field, op, value in rule["when"]:
                    if not isinstance(field, str) or op not in OPS or not number(value):
                        raise ValueError("Invalid condition")

    def step(self, obs):
        # Unreal JSON stores numbers as doubles. Accept 1.0 as frame 1, never bool or 1.5.
        if (self.frame >= self.plan["frames"] or not isinstance(obs, dict) or "age" in obs
                or obs.get("frame") != self.frame or not all(number(x) for x in obs.values())):
            raise ValueError("Invalid or out-of-order observation")
        row = dict(obs, age=self.frame - self.entered)
        before = self.state
        keys = []
        match = None
        if self.frame + 1 < self.plan["frames"]:  # reserve last step for releasing controls
            for index, rule in enumerate(self.plan["states"][before]):
                if any(k not in row for k, _, _ in rule["when"]):
                    raise ValueError("Missing observation")
                if all(OPS[op](row[k], v) for k, op, v in rule["when"]):
                    keys = sorted(set(rule.get("hold", [])))
                    match = index
                    self.state = rule.get("goto", before)
                    if before != self.state:
                        self.entered = self.frame + 1
                    break
        changes = [["up", k] for k in self.held if k not in keys]
        changes.extend(["down", k] for k in keys if k not in self.held)
        self.held = keys
        self.frame += 1
        return dict(observation=obs, state=before, rule=match, after=self.state, changes=changes)

    def pump(self):
        request = self.folder / "observe.json"
        if self.error or not request.is_file():
            return
        try:
            with request.open("rb") as f:
                raw = f.read(16385)
            if len(raw) > 16384:
                raise ValueError("Oversized observation")
            decision = self.step(json.loads(raw, object_pairs_hook=unique_fields))
        except (ValueError, RecursionError, OverflowError) as exc:
            self.error = str(exc)[:200]
            return
        except PermissionError:
            return  # a reader may still have the newly published file open
        publish(request.unlink)
        with (self.folder / "decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(decision, sort_keys=True, allow_nan=False) + "\n")
        tmp = self.folder / "reply.tmp"
        lines = [str(self.frame - 1)] + [" ".join(pair) for pair in decision["changes"]]
        tmp.write_text("\n".join(lines) + "\n", encoding="ascii")
        publish(lambda: tmp.replace(self.folder / "reply.txt"))

    def finish(self):
        complete = (not self.error and self.frame == self.plan["frames"]
                    and not (self.folder / "reply.txt").exists()
                    and (self.folder / "complete.txt").is_file()
                    and (self.folder / "complete.txt").stat().st_size < 32
                    and (self.folder / "complete.txt").read_bytes() == str(self.frame).encode())
        (self.folder / "route.json").write_text(json.dumps(dict(
            complete=complete, frames=self.frame, state=self.state, error=self.error)), encoding="utf-8")
        return complete


def verify(plan, folder):
    """Recompute decisions before grading saved evidence. Return comparable transitions and inputs."""
    route = Route(plan, folder)
    actions = []
    with (folder / "decisions.jsonl").open("rb") as f:
        for _ in range(plan["frames"]):
            line = f.readline(65537)
            if not line or len(line) > 65536:
                raise ValueError("Missing or oversized route decision")
            record = json.loads(line, object_pairs_hook=unique_fields)
            if route.step(record["observation"]) != record:
                raise ValueError(f"Decision mismatch at frame {route.frame - 1}")
            actions.append((record["state"], record["rule"], record["after"], record["changes"]))
        if f.read(1):
            raise ValueError("Unexpected extra decisions")
    if json.loads((folder / "route.json").read_text(encoding="utf-8")) != dict(
            complete=True, frames=route.frame, state=route.state, error=None):
        raise ValueError("Route summary mismatch")
    return actions
