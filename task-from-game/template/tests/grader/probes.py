"""Deterministic measurements for checks.py and private calibration. No model calls."""
import json
import math
import statistics


def number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise ValueError("Expected a finite measurement")
    return x


def field(row, path):
    for segment in path.split("."):
        if isinstance(row, list) and segment.isdecimal() and int(segment) < len(row):
            row = row[int(segment)]
        elif isinstance(row, dict) and segment in row:
            row = row[segment]
        else:
            raise ValueError("Missing field " + path)
    if row is None:
        raise ValueError("Empty field " + path)
    return row


def timeline(rows, max_gap=None):
    prev = None
    if not rows:
        raise ValueError("No observations")
    for row in rows:
        t = number(row["time"])
        if prev is not None:
            if t <= prev:
                raise ValueError("Sample times must strictly increase")
            if max_gap is not None and t - prev > max_gap + 1e-8:
                raise ValueError("Sample gap exceeds the measurement budget")
        prev = t
    return rows


def matches(row, condition):
    value = field(row, condition["field"])
    target, op = condition["value"], condition.get("op", "eq")
    if op in ("eq", "ne"):
        equal = (isinstance(value, bool) == isinstance(target, bool)) and value == target
        return equal if op == "eq" else not equal
    a, b = number(value), number(target)
    return {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]


def event_time(rows, condition):
    """First matching sample or requested rising edge after the start time."""
    previous = False
    for row in timeline(rows):
        hit = matches(row, condition)
        t = row["time"]
        if (hit and (not condition.get("edge") or not previous)
                and condition.get("after", 0) <= t <= condition.get("until", math.inf)):
            return t
        previous = hit
    raise ValueError("Event never observed: " + json.dumps(condition))


def select(rows, since=None, window=None, min_samples=1, max_gap=None):
    """Windows are seconds relative to an observed event or to t=0."""
    timeline(rows)
    origin = event_time(rows, since) if since else 0
    lo, hi = window if window is not None else (0, math.inf)
    subset = [r for r in rows if lo - 1e-8 <= r["time"] - origin <= hi + 1e-8]
    if len(subset) < max(1, min_samples):
        raise ValueError("Insufficient samples in measurement window")
    if max_gap is not None and window is not None:
        if subset[0]["time"] - origin - lo > max_gap or hi + origin - subset[-1]["time"] > max_gap:
            raise ValueError("Incomplete window coverage")
    return timeline(subset, max_gap)


def measure(rows, path, agg="last", **scope):
    sample = select(rows, **scope)
    series = [field(r, path) for r in sample]
    if agg == "count":
        return len(series)
    if agg == "changes":
        return sum(a != b for a, b in zip(series, series[1:]))
    values = [number(v) for v in series]
    if agg == "delta" and len(values) < 2:
        raise ValueError("Delta needs at least two measurements")
    return {"first": lambda: values[0], "last": lambda: values[-1],
            "delta": lambda: values[-1] - values[0], "min": lambda: min(values),
            "max": lambda: max(values), "mean": lambda: statistics.fmean(values),
            "span": lambda: max(values) - min(values), "median": lambda: statistics.median(values)}[agg]()


def agreement(a, b, tolerance, lag=0, time_slop=1e-6):
    """Compare (time, value) pairs. Missing or unmatched observations count against agreement."""
    if not a or not b or tolerance < 0 or time_slop < 0:
        raise ValueError("Need two independent series and nonnegative tolerances")
    for series in (a, b):
        timeline([{"time": t} for t, _ in series])
    i = matched = good = 0
    for t, x in a:
        goal = t + lag
        while i < len(b) and b[i][0] < goal - time_slop:
            i += 1
        if i < len(b) and abs(b[i][0] - goal) <= time_slop:
            y = b[i][1]
            i += 1
            if x is not None and y is not None:
                matched += 1
                good += abs(number(x) - number(y)) <= tolerance
    if not matched:
        raise ValueError("No comparable observations")
    return {"fraction": good / len(a), "matched": matched, "expected": len(a)}


def vector(r, paths):
    if not paths:
        raise ValueError("Missing coordinate paths")
    return tuple(number(field(r, p)) for p in paths)


def motion(rows, axes, up=-1, **scope):
    """Use seconds and one consistent distance unit. Gravity applies only to an isolated flight."""
    sample = select(rows, **scope)
    if len(sample) < 3:
        raise ValueError("Motion needs at least three observations")
    xyz = [vector(r, axes) for r in sample]
    dt = [b["time"] - a["time"] for a, b in zip(sample, sample[1:])]
    steps = [math.dist(a, b) for a, b in zip(xyz, xyz[1:])]
    speeds = [step / s for step, s in zip(steps, dt)]
    vz = [(b[up] - a[up]) / s for a, b, s in zip(xyz, xyz[1:], dt)]
    acc = [2 * (b - a) / (dt[i] + dt[i+1]) for i, (a, b) in enumerate(zip(vz, vz[1:]))]
    # Deviation from constant velocity across three samples, including irregular frame times.
    jitter = []
    for i, (a, b, c) in enumerate(zip(xyz, xyz[1:], xyz[2:])):
        frac = dt[i] / (dt[i] + dt[i + 1])
        jitter.append(math.dist(b, [x + frac * (z - x) for x, z in zip(a, c)]))
    height = [p[up] for p in xyz]
    return dict(samples=len(sample), distance=sum(steps), displacement=math.dist(xyz[0], xyz[-1]),
                peak_speed=max(speeds), largest_step=max(steps), height_range=max(height)-min(height),
                peak_deviation=max(jitter), median_vertical_acceleration=statistics.median(acc))


def contact(rows, a, b, radius_a, radius_b, **scope):
    """Swept sphere proxies with linearly interpolated centres. No claim about mesh intersections."""
    if len(a) != len(b) or min(number(radius_a), number(radius_b)) < 0:
        raise ValueError("Check dimensions and proxy radii")
    sample = select(rows, **scope)
    if len(sample) < 2:
        raise ValueError("Swept contacts need two samples")
    radius = radius_a + radius_b
    rel = [[x-y for x, y in zip(vector(r, a), vector(r, b))] for r in sample]
    gaps = [math.hypot(*p) - radius for p in rel]
    swept, crossings = [], 0
    for i, (x, y) in enumerate(zip(rel, rel[1:])):
        d = [v-u for u, v in zip(x, y)]
        norm = sum(v*v for v in d)
        t = min(1, max(0, -sum(u*v for u, v in zip(x, d))/norm)) if norm else 0
        gap = math.hypot(*(u+t*v for u, v in zip(x, d))) - radius
        swept.append(gap)
        crossings += gap < 0 and min(gaps[i:i+2]) > 0
    return dict(samples=len(sample), min_gap=min(gaps), max_gap=max(gaps),
                overlap_samples=sum(v < 0 for v in gaps), peak_depth=max(0, -min(swept)),
                between_sample_crossings=crossings)


def region(rgb, width, height, rect, previous=None, diff=8):
    """RGB24 bytes. Compare a normalized rectangle in independently recorded frames."""
    if len(rgb) != width*height*3 or (previous is not None and len(previous) != len(rgb)):
        raise ValueError("Incomplete RGB frame")
    l, t, r, b = rect
    if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
        raise ValueError("Invalid region")
    sums = [0, 0, 0]
    count = changed = 0
    for y in range(int(t*height), int(b*height)):
        for x in range(int(l*width), int(r*width)):
            idx = (y*width + x)*3
            for c in range(3):
                sums[c] += rgb[idx+c]
            if previous is not None:
                changed += any(abs(rgb[idx+c]-previous[idx+c]) > diff for c in range(3))
            count += 1
    if not count:
        raise ValueError("Empty region")
    avg = [x/count for x in sums]
    return dict(rgb=avg, luma=sum(a*b for a, b in zip(avg, (.2126, .7152, .0722))),
                changed=changed/count if previous is not None else None)


def stability(positive, negative, threshold, direction="ge", resolution=0):
    """Check a declared boundary against repeat spread and measurement precision. Never fit a cutoff."""
    if direction not in ("ge", "le") or number(resolution) < 0:
        raise ValueError("Use ge or le and a nonnegative resolution")
    sign = 1 if direction == "ge" else -1
    a, b = [[sign * (number(x) - number(threshold)) for x in series] for series in (positive, negative)]
    if min(len(a), len(b)) < 2:
        raise ValueError("Repeat each side at least twice")
    noise = max(max(a)-min(a), max(b)-min(b), resolution)
    margin = min(min(a), -max(b))
    verdict = ("wrong-side" if min(a) < 0 or max(b) >= 0 else
               "fragile" if margin <= noise else "stable")
    return dict(verdict=verdict, margin=margin, noise=noise, positive_min_margin=min(a),
                negative_min_margin=-max(b), threshold=threshold, direction=direction)


def evaluate(rows, spec):
    kind = spec.get("kind", "measure")
    fn = {"measure": measure, "motion": motion, "contact": contact, "event": event_time}[kind]
    return fn(rows, **{k: v for k, v in spec.items() if k != "kind"})


def audio_events(source, *, asset=None, sound_class=None, after=None, until=None, device=None):
    """Load and optionally filter Audio.SoundStart events from a .utrace file, JSONL/JSON file, bytes, or rows."""
    from pathlib import Path

    if isinstance(source, (bytes, bytearray)):
        try:
            from . import utrace_parser
        except ImportError:
            import utrace_parser
        rows, _, _ = utrace_parser.parse_utrace_bytes(bytes(source))
    elif isinstance(source, (str, Path)):
        path = Path(source)
        suffix = path.suffix.lower()
        if suffix == ".utrace":
            try:
                from . import utrace_parser
            except ImportError:
                import utrace_parser
            rows, _, _ = utrace_parser.parse_utrace(path)
        elif suffix == ".json":
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(loaded, list):
                raise ValueError("Expected a JSON list of audio event objects")
            rows = loaded
        else:
            rows = []
            for raw in path.read_text(encoding="utf-8-sig").splitlines():
                line = raw.strip()
                if line:
                    rows.append(json.loads(line))
    else:
        rows = list(source)

    lo = number(after) if after is not None else -math.inf
    hi = number(until) if until is not None else math.inf
    asset_needle = asset.lower() if isinstance(asset, str) else None
    class_needle = sound_class.lower() if isinstance(sound_class, str) else None
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Audio event row must be a dict")
        t = number(row["trace_s"])
        if not (lo - 1e-8 <= t <= hi + 1e-8):
            continue
        if device is not None and row.get("device") != device:
            continue
        row_asset = str(row.get("asset", ""))
        row_class = str(row.get("sound_class", ""))
        if asset is not None:
            if callable(asset):
                if not asset(row_asset):
                    continue
            elif asset_needle not in row_asset.lower():
                continue
        if sound_class is not None:
            if callable(sound_class):
                if not sound_class(row_class):
                    continue
            elif class_needle not in row_class.lower():
                continue
        result.append(dict(row))
    return result
