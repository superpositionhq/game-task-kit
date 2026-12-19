"""Reusable deterministic visual and 3D geometry quality probes.

Provides three composable, engine-agnostic measurement building blocks:

1. Fast exact 3D mesh clipping:
   - X-axis sweep-and-prune AABB overlap discovery (avoiding O(N^2) pair scans)
   - Mathematically exact AABB point pre-filter before ``trimesh.proximity.signed_distance``
   - Non-watertight convex-hull and separating-axis fallbacks for open meshes (foliage, shells)
   - Scene-instance gating that never penalizes clean scenes with few or zero overlaps

2. Coplanar z-fighting and decoupled temporal flicker detection:
   - Triangle plane-key quantization and coplanar overlap pair detection
   - Consecutive-frame sign-flip and 8-connected pixel cluster detection
   - Decoupled flicker reporting where missing coplanar geometry (``coplanar=None``)
     never suppresses or zeros out valid temporal flicker measurements

3. Adjacent-sample UI placeholder detection and OCR normalization:
   - Two-consecutive-sample persistence rule rejecting single-frame transient OCR noise
   - Conservative ``O``/``0`` unit normalization for OCR output only
   - Strict ban on severe placeholder tokens (``TODO``, ``TBD``, ``FIXME``, ``NULL``, ``NaN``)
     at any frame share, including a single sample
   - Separate OCR and widget-tree placeholder pattern sets so drawn HUD bars and dividers
     (``---``, ``===``, ``|||``) are not misread as placeholder text

All optional dependencies (``numpy``, ``scipy``, ``trimesh``, ``cv2``, ``PIL``) are loaded
lazily so this module imports and runs cleanly in minimal Python environments.
"""
from __future__ import annotations

import bisect
from collections import Counter
import json
import math
from pathlib import Path
import random
import re
import shutil
import subprocess
import time

try:
    import numpy as np
except ImportError:  # pragma: no cover - covered by pure-Python fallback tests
    np = None


# ---------------------------------------------------------------------------
# Internal math & array helpers (numpy-accelerated with pure-Python fallback)
# ---------------------------------------------------------------------------

def _as_vec3(v):
    return (float(v[0]), float(v[1]), float(v[2]))


def _as_points_list(pts):
    if pts is None:
        return []
    if np is not None and isinstance(pts, np.ndarray):
        return [tuple(float(c) for c in row) for row in pts.reshape(-1, 3)]
    return [tuple(float(c) for c in row) for row in pts]


def _as_faces_list(faces):
    if faces is None:
        return []
    if np is not None and isinstance(faces, np.ndarray):
        return [tuple(int(c) for c in row) for row in faces.reshape(-1, 3)]
    return [tuple(int(c) for c in row) for row in faces]


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_norm(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _aabb_volume(lo, hi):
    dx = max(0.0, float(hi[0]) - float(lo[0]))
    dy = max(0.0, float(hi[1]) - float(lo[1]))
    dz = max(0.0, float(hi[2]) - float(lo[2]))
    return dx * dy * dz


def _quat_to_rot_matrix(quat):
    """Return 3x3 rotation matrix rows for unit quaternion (x, y, z, w)."""
    x, y, z, w = (float(c) for c in quat)
    return (
        (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)),
        (2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)),
        (2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)),
    )


def _read_jsonl(path):
    rows = []
    p = Path(path)
    if p.is_file():
        with p.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


# ---------------------------------------------------------------------------
# Building Block 1: Fast Exact 3D Mesh Clipping
# ---------------------------------------------------------------------------

DEFAULT_CONTACT_TOL_M = 0.02
DEFAULT_CLIP_DEPTH_M = 0.05
DEFAULT_CLIP_SHARE = 0.05
DEFAULT_PROP_SINK_RATIO = 0.10
DEFAULT_PAIRS_SAMPLE_CAP = 4000
DEFAULT_MIN_SCENE_INSTANCES = 100


def load_mesh_instances(
    dump_path,
    *,
    classify=None,
    allowed_categories=None,
    prop_categories=("props",),
    unit_scale=0.01,
    static_components=(
        "StaticMeshComponent",
        "InstancedStaticMeshComponent",
        "HierarchicalInstancedStaticMeshComponent",
    ),
):
    """Load mesh instances from a JSONL geometry dump into meter-space dicts.

    Expects ``{"t": "mesh", "mesh": name, "v": [...], "i": [...]}`` definitions and
    ``{"t": "inst", "mesh": name, "loc": [x,y,z], "quat": [x,y,z,w], "scale": [sx,sy,sz],
    "min": [x,y,z], "max": [x,y,z]}`` records. ``unit_scale`` converts source units to
    meters (default ``0.01`` for centimeters to meters).
    """
    meshes = {}
    raw_insts = []
    extents = {}
    seen_meshes = set()

    for row in _read_jsonl(dump_path):
        kind = row.get("t")
        if kind == "mesh":
            name = row.get("mesh")
            if name in seen_meshes:
                extents[name] = None
            if row.get("i"):
                if np is not None:
                    verts = np.asarray(row["v"], dtype=float).reshape(-1, 3)
                    faces = np.asarray(row["i"], dtype=np.int64).reshape(-1, 3)
                    meshes[name] = (verts, faces)
                    if (
                        name not in seen_meshes
                        and row.get("verts") == len(verts)
                        and row.get("tris") == len(faces)
                        and len(verts)
                        and len(faces)
                        and np.isfinite(verts).all()
                        and faces.min() >= 0
                        and faces.max() < len(verts)
                    ):
                        extents[name] = np.max(np.abs(verts), axis=0)
                else:
                    flat_v = [float(x) for x in row["v"]]
                    flat_i = [int(x) for x in row["i"]]
                    verts = [tuple(flat_v[k : k + 3]) for k in range(0, len(flat_v), 3)]
                    faces = [tuple(flat_i[k : k + 3]) for k in range(0, len(flat_i), 3)]
                    meshes[name] = (verts, faces)
                    if (
                        name not in seen_meshes
                        and row.get("verts") == len(verts)
                        and row.get("tris") == len(faces)
                        and verts
                        and faces
                        and all(math.isfinite(c) for p in verts for c in p)
                        and all(0 <= idx < len(verts) for tri in faces for idx in tri)
                    ):
                        extents[name] = (
                            max(abs(p[0]) for p in verts),
                            max(abs(p[1]) for p in verts),
                            max(abs(p[2]) for p in verts),
                        )
            seen_meshes.add(name)
        elif kind == "inst":
            raw_insts.append(row)

    allowed = set(allowed_categories) if allowed_categories is not None else None
    prop_set = set(prop_categories)
    static_set = set(static_components)
    out = []

    for row in raw_insts:
        name = row.get("mesh", "")
        if name not in meshes:
            continue
        category = classify(name) if classify is not None else row.get("cat", "props")
        if allowed is not None and category not in allowed:
            continue
        verts, faces = meshes[name]
        quat = row["quat"]
        scale = row["scale"]
        loc = row["loc"]
        rot = _quat_to_rot_matrix(quat)

        if np is not None:
            rot_arr = np.asarray(rot, dtype=float)
            scale_arr = np.asarray(scale, dtype=float)
            loc_arr = np.asarray(loc, dtype=float)
            world_v = (verts * scale_arr) @ rot_arr.T + loc_arr
            quat_norm = float(np.linalg.norm(quat))
            finite_wv = bool(np.isfinite(world_v).all())
            max_abs_wv = float(np.max(np.abs(world_v))) if len(world_v) and finite_wv else 0.0
            world_v_m = world_v * unit_scale
            box_min = np.asarray(row["min"], dtype=float) * unit_scale
            box_max = np.asarray(row["max"], dtype=float) * unit_scale
        else:
            sx, sy, sz = (float(c) for c in scale)
            lx, ly, lz = (float(c) for c in loc)
            world_v = []
            for vx, vy, vz in verts:
                sv = (vx * sx, vy * sy, vz * sz)
                world_v.append(
                    (
                        _vec_dot(sv, rot[0]) + lx,
                        _vec_dot(sv, rot[1]) + ly,
                        _vec_dot(sv, rot[2]) + lz,
                    )
                )
            quat_norm = math.sqrt(sum(float(c) * float(c) for c in quat))
            finite_wv = all(math.isfinite(c) for p in world_v for c in p)
            max_abs_wv = max((abs(c) for p in world_v for c in p), default=0.0) if finite_wv else 0.0
            world_v_m = [
                (p[0] * unit_scale, p[1] * unit_scale, p[2] * unit_scale) for p in world_v
            ]
            box_min = tuple(float(c) * unit_scale for c in row["min"])
            box_max = tuple(float(c) * unit_scale for c in row["max"])

        actor = None if category in prop_set else row.get("actor_name")
        uncertainty = None
        radius = extents.get(name)
        if (
            radius is not None
            and row.get("comp") in static_set
            and abs(quat_norm - 1.0) <= 2e-6
            and finite_wv
        ):
            abs_scale = tuple(abs(float(c)) + 0.005 for c in scale)
            rad_tuple = tuple(float(c) for c in radius)
            scaled_rad = tuple((rad_tuple[k] + 0.05) * abs_scale[k] for k in range(3))
            error_src = (
                0.009
                + 0.005 * _vec_norm(rad_tuple)
                + 0.05 * _vec_norm(abs_scale)
                + 1e-5 * _vec_norm(scaled_rad)
            )
            uncertainty = (error_src + 1e-12 * (1.0 + max_abs_wv)) * unit_scale

        out.append(
            {
                "mesh": name,
                "cat": category,
                "family": row.get("family") or category,
                "actor": actor,
                "loc": tuple(float(c) for c in loc),
                "quat": tuple(float(c) for c in quat),
                "v": world_v_m,
                "f": faces,
                "_uncertainty": uncertainty,
                "min": box_min,
                "max": box_max,
            }
        )
    return out


def group_same_object(instances):
    """Assign a union-find group id per instance sharing an actor name or transform.

    Joins instances that share a non-empty ``actor`` name or share the same rounded
    ``(loc, quat)`` transform (e.g., separate mesh components of one prop or structure).
    """
    parent = list(range(len(instances)))

    def find(idx):
        while parent[idx] != idx:
            parent[idx] = parent[parent[idx]]
            idx = parent[idx]
        return idx

    first = {}
    for idx, inst in enumerate(instances):
        keys = []
        actor = inst.get("actor")
        if actor:
            keys.append(("a", actor))
        loc = inst.get("loc")
        quat = inst.get("quat")
        if loc is not None and quat is not None:
            keys.append(
                ("t",)
                + tuple(round(float(c), 0) for c in loc)
                + tuple(round(float(c), 3) for c in quat)
            )
        for key in keys:
            if key in first:
                ri, rj = find(idx), find(first[key])
                if ri != rj:
                    parent[ri] = rj
            else:
                first[key] = idx
    return [find(idx) for idx in range(len(instances))]


def _sweep_aabb_overlaps_python(instances, *, skip_same_actor=True, groups=None):
    n = len(instances)
    if n < 2:
        return []
    lo = [_as_vec3(inst["min"]) for inst in instances]
    hi = [_as_vec3(inst["max"]) for inst in instances]
    if groups is not None:
        actors = [groups[i] for i in range(n)]
    else:
        actors = [inst.get("actor") or "" for inst in instances]

    order = sorted(range(n), key=lambda idx: lo[idx][0])
    left_x = [lo[idx][0] for idx in order]
    pairs = []

    for pos, i in enumerate(order):
        hi_ix, hi_iy, hi_iz = hi[i]
        lo_ix, lo_iy, lo_iz = lo[i]
        stop = bisect.bisect_left(left_x, hi_ix, pos + 1)
        act_i = actors[i]
        for other_pos in range(pos + 1, stop):
            j = order[other_pos]
            if skip_same_actor:
                if groups is not None:
                    if act_i == actors[j]:
                        continue
                elif act_i and act_i == actors[j]:
                    continue
            lo_jx, lo_jy, lo_jz = lo[j]
            hi_jx, hi_jy, hi_jz = hi[j]
            if (
                min(hi_ix, hi_jx) > max(lo_ix, lo_jx)
                and min(hi_iy, hi_jy) > max(lo_iy, lo_jy)
                and min(hi_iz, hi_jz) > max(lo_iz, lo_jz)
            ):
                pairs.append((i, j) if i < j else (j, i))

    pairs.sort()
    return pairs


def sweep_aabb_overlaps(instances, *, skip_same_actor=True, groups=None, block_size=64):
    """Find all overlapping AABB index pairs ``(i, j)`` with ``i < j`` via X-axis sweep-and-prune.

    Prunes disjoint X intervals using binary search on sorted ``min[0]`` coordinates,
    avoiding O(N^2) brute-force comparisons on sparse scenes while returning the exact
    same canonical lexicographically sorted pair list.
    """
    n = len(instances)
    if n < 2:
        return np.zeros((0, 2), dtype=np.int64) if np is not None else []
    if np is None:
        return _sweep_aabb_overlaps_python(
            instances, skip_same_actor=skip_same_actor, groups=groups
        )

    lo = np.asarray([inst["min"] for inst in instances], dtype=float)
    hi = np.asarray([inst["max"] for inst in instances], dtype=float)
    if groups is not None:
        grp = np.asarray(groups)
        act = None
    else:
        grp = None
        act = np.asarray([inst.get("actor") or "" for inst in instances])

    order = np.argsort(lo[:, 0], kind="stable")
    left = lo[order, 0]
    chunks = []

    for start in range(0, len(order), max(1, int(block_size))):
        ids = order[start : start + block_size]
        stop = int(np.searchsorted(left, np.max(hi[ids, 0])))
        other = order[start:stop]
        if len(other) <= 1:
            continue
        ov = np.all(
            np.minimum(hi[ids, None], hi[other]) > np.maximum(lo[ids, None], lo[other]),
            axis=2,
        )
        ri, rj = np.nonzero(ov)
        later = rj > ri
        if not np.any(later):
            continue
        a = ids[ri[later]]
        b = other[rj[later]]
        if skip_same_actor:
            if grp is not None:
                keep = grp[a] != grp[b]
            else:
                keep = (act[a] == "") | (act[a] != act[b])
            a, b = a[keep], b[keep]
        if len(a):
            chunks.append(np.column_stack([np.minimum(a, b), np.maximum(a, b)]))

    if not chunks:
        return np.zeros((0, 2), dtype=np.int64)
    pairs = np.concatenate(chunks, axis=0)
    return pairs[np.lexsort((pairs[:, 1], pairs[:, 0]))]


def separated_by_axis(a, b):
    """Conservative separating-axis proof between two complete static meshes.

    Returns ``True`` only when both instances provide finite vertices and explicit
    non-None uncertainty bounds (``_uncertainty`` or ``uncertainty``) and a separating
    plane exists with margin strictly greater than their combined uncertainty.
    """
    unc_a = a.get("_uncertainty", a.get("uncertainty"))
    unc_b = b.get("_uncertainty", b.get("uncertainty"))
    if unc_a is None or unc_b is None:
        return False
    margin = float(unc_a) + float(unc_b)

    if np is not None:
        for inst in (a, b):
            if "_extent" not in inst:
                v = inst.get("v")
                if v is None:
                    return False
                arr = np.asarray(v, dtype=float).reshape(-1, 3)
                if not len(arr) or not np.isfinite(arr).all():
                    return False
                inst["_extent"] = (arr.min(0), arr.max(0), arr.mean(0), arr)
        al, ah, ac, av = a["_extent"]
        bl, bh, bc, bv = b["_extent"]
        if np.any(bl - ah > margin) or np.any(al - bh > margin):
            return True
        axis = bc - ac
        norm = float(np.linalg.norm(axis))
        return bool(norm > 0.0 and float(np.min(bv @ axis) - np.max(av @ axis)) > margin * norm)

    extents = []
    for inst in (a, b):
        verts = _as_points_list(inst.get("v"))
        if not verts or not all(math.isfinite(c) for p in verts for c in p):
            return False
        lo = tuple(min(p[k] for p in verts) for k in range(3))
        hi = tuple(max(p[k] for p in verts) for k in range(3))
        cen = tuple(sum(p[k] for p in verts) / len(verts) for k in range(3))
        extents.append((lo, hi, cen, verts))
    (al, ah, ac, av), (bl, bh, bc, bv) = extents
    if any(bl[k] - ah[k] > margin or al[k] - bh[k] > margin for k in range(3)):
        return True
    axis = _vec_sub(bc, ac)
    norm = _vec_norm(axis)
    if norm <= 0.0:
        return False
    min_b = min(_vec_dot(p, axis) for p in bv)
    max_a = max(_vec_dot(p, axis) for p in av)
    return (min_b - max_a) > margin * norm


def filter_points_in_aabb(points, box_min, box_max):
    """Mathematically exact AABB pre-filter for signed-distance queries.

    Any point outside ``[box_min, box_max]`` lies strictly outside the target mesh
    (negative signed distance), so excluding it before ``signed_distance`` is exact.
    """
    if np is not None:
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        if not len(pts):
            return pts
        lo = np.asarray(box_min, dtype=float)
        hi = np.asarray(box_max, dtype=float)
        mask = np.all((pts >= lo) & (pts <= hi), axis=1)
        return pts[mask]

    lo = _as_vec3(box_min)
    hi = _as_vec3(box_max)
    return [
        p
        for p in _as_points_list(points)
        if lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1] and lo[2] <= p[2] <= hi[2]
    ]


def sample_surface_points(instance, n_points=300, seed=1):
    """Deterministically sample area-weighted points on a mesh surface.

    Caches samples on the instance keyed by ``(n_points, seed)``.
    """
    cache = instance.setdefault("_surface_pts_cache", {})
    key = (int(n_points), int(seed))
    if key in cache:
        return cache[key]

    verts_raw = instance.get("v")
    faces_raw = instance.get("f")

    if np is not None:
        verts = np.asarray(verts_raw, dtype=float).reshape(-1, 3) if verts_raw is not None else np.zeros((0, 3))
        faces = np.asarray(faces_raw, dtype=np.int64).reshape(-1, 3) if faces_raw is not None else np.zeros((0, 3), dtype=np.int64)
        if len(faces) and len(verts):
            tri = verts[faces]
            areas = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
            rng = np.random.default_rng(seed)
            total_area = float(areas.sum())
            if total_area > 0.0:
                idx = rng.choice(len(tri), n_points, p=areas / total_area)
            else:
                idx = rng.integers(0, len(tri), n_points)
            u, v = rng.random((2, n_points))
            flip = (u + v) > 1.0
            u[flip], v[flip] = 1.0 - u[flip], 1.0 - v[flip]
            chosen = tri[idx]
            pts = (
                chosen[:, 0]
                + u[:, None] * (chosen[:, 1] - chosen[:, 0])
                + v[:, None] * (chosen[:, 2] - chosen[:, 0])
            )
        else:
            pts = verts
        cache[key] = pts
        return pts

    verts = _as_points_list(verts_raw)
    faces = _as_faces_list(faces_raw)
    if not faces or not verts:
        cache[key] = verts
        return verts

    tris = [(verts[f[0]], verts[f[1]], verts[f[2]]) for f in faces]
    areas = [0.5 * _vec_norm(_vec_cross(_vec_sub(t[1], t[0]), _vec_sub(t[2], t[0]))) for t in tris]
    total_area = sum(areas)
    rng = random.Random(seed)
    if total_area > 0.0:
        indices = rng.choices(range(len(tris)), weights=areas, k=n_points)
    else:
        indices = [rng.randrange(len(tris)) for _ in range(n_points)]
    pts = []
    for idx in indices:
        a0, a1, a2 = tris[idx]
        u = rng.random()
        v = rng.random()
        if u + v > 1.0:
            u, v = 1.0 - u, 1.0 - v
        pts.append(
            (
                a0[0] + u * (a1[0] - a0[0]) + v * (a2[0] - a0[0]),
                a0[1] + u * (a1[1] - a0[1]) + v * (a2[1] - a0[1]),
                a0[2] + u * (a1[2] - a0[2]) + v * (a2[2] - a0[2]),
            )
        )
    cache[key] = pts
    return pts


def _get_trimesh_object(instance, trimesh_module):
    cached = instance.get("_tm")
    if cached is not None:
        return cached
    verts = instance.get("v")
    faces = instance.get("f")
    if np is not None:
        verts = np.asarray(verts, dtype=float).reshape(-1, 3)
        faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    mesh = trimesh_module.Trimesh(verts, faces, process=False)
    instance["_tm"] = mesh
    return mesh


def convex_hull_solid(instance):
    """Build a closed convex solid representation for an instance.

    Returns ``(hull_vertices, plane_equations, surface_centroids, surface_weights)``.
    Uses ``scipy.spatial.ConvexHull`` when installed and vertices span 3D; otherwise
    falls back cleanly to the instance AABB planes while retaining actual vertices for
    separating-axis checks.
    """
    if "_hull_solid" in instance:
        return instance["_hull_solid"]

    lo = _as_vec3(instance["min"])
    hi = _as_vec3(instance["max"])

    if np is not None:
        v_raw = instance.get("v")
        f_raw = instance.get("f")
        verts = (
            np.asarray(v_raw, dtype=float).reshape(-1, 3)
            if v_raw is not None and len(v_raw)
            else np.array(
                [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])],
                dtype=float,
            )
        )
        faces = (
            np.asarray(f_raw, dtype=np.int64).reshape(-1, 3)
            if f_raw is not None and len(f_raw)
            else np.zeros((0, 3), dtype=np.int64)
        )
        if len(faces) and v_raw is not None and len(v_raw):
            tri = verts[faces]
            area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
            ok = area > 1e-8
            if np.any(ok):
                cen, weights = tri[ok].mean(axis=1), area[ok]
            else:
                cen, weights = verts, np.ones(len(verts), dtype=float)
        else:
            cen, weights = verts, np.ones(len(verts), dtype=float)

        hull_eq = None
        hull_verts = verts
        try:
            from scipy.spatial import ConvexHull

            hull = ConvexHull(verts)
            hull_verts = verts[hull.vertices]
            hull_eq = hull.equations
        except Exception:
            hull_eq = np.array(
                [
                    [-1.0, 0.0, 0.0, lo[0]],
                    [1.0, 0.0, 0.0, -hi[0]],
                    [0.0, -1.0, 0.0, lo[1]],
                    [0.0, 1.0, 0.0, -hi[1]],
                    [0.0, 0.0, -1.0, lo[2]],
                    [0.0, 0.0, 1.0, -hi[2]],
                ],
                dtype=float,
            )
            if v_raw is None or not len(v_raw):
                hull_verts = np.array(
                    [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])],
                    dtype=float,
                )
        solid = (hull_verts, hull_eq, cen, weights)
        instance["_hull_solid"] = solid
        return solid

    verts = _as_points_list(instance.get("v"))
    if not verts:
        verts = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    faces = _as_faces_list(instance.get("f"))
    cen = []
    weights = []
    if faces and instance.get("v"):
        for f0, f1, f2 in faces:
            p0, p1, p2 = verts[f0], verts[f1], verts[f2]
            area = 0.5 * _vec_norm(_vec_cross(_vec_sub(p1, p0), _vec_sub(p2, p0)))
            if area > 1e-8:
                cen.append(((p0[0] + p1[0] + p2[0]) / 3.0, (p0[1] + p1[1] + p2[1]) / 3.0, (p0[2] + p1[2] + p2[2]) / 3.0))
                weights.append(area)
    if not cen:
        cen = list(verts)
        weights = [1.0] * len(verts)

    eq = [
        (-1.0, 0.0, 0.0, lo[0]),
        (1.0, 0.0, 0.0, -hi[0]),
        (0.0, -1.0, 0.0, lo[1]),
        (0.0, 1.0, 0.0, -hi[1]),
        (0.0, 0.0, -1.0, lo[2]),
        (0.0, 0.0, 1.0, -hi[2]),
    ]
    solid = (verts, eq, cen, weights)
    instance["_hull_solid"] = solid
    return solid


def hull_pair_depth(a, b, *, contact_tol=DEFAULT_CONTACT_TOL_M):
    """Measure ``(depth_m, surface_share)`` between two instances as convex solids.

    Safe for open / non-watertight static meshes (trees, foliage cards, open shells).
    Uses separating-axis projection over both solids' face normals plus the centroid
    axis; returns ``(depth, share)`` where ``share`` is the area-weighted fraction of
    ``a``'s surface lying deeper than ``contact_tol`` inside ``b``'s hull.
    """
    av, aeq, acen, aw = convex_hull_solid(a)
    bv, beq, _, _ = convex_hull_solid(b)

    if np is not None:
        normals = [aeq[:, :3], beq[:, :3]]
        axis = bv.mean(axis=0) - av.mean(axis=0)
        axis_norm = float(np.linalg.norm(axis))
        if axis_norm > 1e-12:
            normals.append((axis / axis_norm).reshape(1, 3))
        n = np.vstack(normals)
        pa = av @ n.T
        pb = bv @ n.T
        ov = np.minimum(pa.max(axis=0), pb.max(axis=0)) - np.maximum(pa.min(axis=0), pb.min(axis=0))
        depth = max(0.0, float(ov.min()))
        if depth <= contact_tol:
            return depth, 0.0
        inside = (acen @ beq[:, :3].T + beq[:, 3]).max(axis=1) < -contact_tol
        total_w = float(aw.sum())
        return depth, float(aw[inside].sum() / max(total_w, 1e-12))

    axes = [(eq[0], eq[1], eq[2]) for eq in aeq] + [(eq[0], eq[1], eq[2]) for eq in beq]
    ca = tuple(sum(p[k] for p in av) / len(av) for k in range(3))
    cb = tuple(sum(p[k] for p in bv) / len(bv) for k in range(3))
    diff = _vec_sub(cb, ca)
    dnorm = _vec_norm(diff)
    if dnorm > 1e-12:
        axes.append((diff[0] / dnorm, diff[1] / dnorm, diff[2] / dnorm))

    min_ov = math.inf
    for ax in axes:
        pa = [_vec_dot(p, ax) for p in av]
        pb = [_vec_dot(p, ax) for p in bv]
        ov = min(max(pa), max(pb)) - max(min(pa), min(pb))
        if ov < min_ov:
            min_ov = ov
    depth = max(0.0, float(min_ov))
    if depth <= contact_tol:
        return depth, 0.0

    inside_w = 0.0
    total_w = sum(aw)
    for point, weight in zip(acen, aw):
        signed_max = max(eq[0] * point[0] + eq[1] * point[1] + eq[2] * point[2] + eq[3] for eq in beq)
        if signed_max < -contact_tol:
            inside_w += weight
    return depth, float(inside_w / max(total_w, 1e-12))


def box_pair_depth(a, b):
    """Fast AABB overlap fallback ``(depth_m, volume_ratio)`` with separating-axis guard."""
    alo, ahi = _as_vec3(a["min"]), _as_vec3(a["max"])
    blo, bhi = _as_vec3(b["min"]), _as_vec3(b["max"])
    dims = (
        min(ahi[0], bhi[0]) - max(alo[0], blo[0]),
        min(ahi[1], bhi[1]) - max(alo[1], blo[1]),
        min(ahi[2], bhi[2]) - max(alo[2], blo[2]),
    )
    if dims[0] <= 0.0 or dims[1] <= 0.0 or dims[2] <= 0.0:
        return 0.0, 0.0
    if separated_by_axis(a, b):
        return 0.0, 0.0
    ov_vol = dims[0] * dims[1] * dims[2]
    min_vol = min(_aabb_volume(alo, ahi), _aabb_volume(blo, bhi))
    return float(min(dims)), float(ov_vol / max(1e-9, min_vol))


def surface_pair_depth(
    a,
    b,
    *,
    n_points=300,
    seed=1,
    contact_tol=DEFAULT_CONTACT_TOL_M,
    trimesh_module=None,
    fallback_non_watertight=True,
):
    """Exact AABB-prefiltered signed-distance depth with non-watertight convex-hull fallback.

    Samples ``a``'s surface, discards points outside ``b``'s world AABB before invoking
    ``trimesh.proximity.signed_distance(B, pts_in_box)``. When ``B`` is non-watertight
    (such as open foliage or single-sided shells) and ``fallback_non_watertight`` is True,
    automatically delegates to :func:`hull_pair_depth`.
    """
    tm = trimesh_module
    if tm is None:
        try:
            import trimesh as tm  # type: ignore[no-redef]
        except ImportError:
            if a.get("v") is not None and b.get("v") is not None:
                return hull_pair_depth(a, b, contact_tol=contact_tol)
            return box_pair_depth(a, b)

    if a.get("v") is None or b.get("v") is None or a.get("f") is None or b.get("f") is None:
        return box_pair_depth(a, b)

    mesh_b = _get_trimesh_object(b, tm)
    if fallback_non_watertight and not getattr(mesh_b, "is_watertight", True):
        return hull_pair_depth(a, b, contact_tol=contact_tol)

    pts = sample_surface_points(a, n_points=n_points, seed=seed)
    total_pts = len(pts)
    if total_pts == 0:
        return 0.0, 0.0

    in_box = filter_points_in_aabb(pts, b["min"], b["max"])
    if len(in_box) == 0:
        return 0.0, 0.0

    sd = tm.proximity.signed_distance(mesh_b, in_box)
    if np is not None:
        sd_arr = np.asarray(sd, dtype=float)
        if not len(sd_arr):
            return 0.0, 0.0
        inside_count = int(np.sum(sd_arr > 0.0))
        max_depth = max(0.0, float(np.max(sd_arr)))
    else:
        sd_list = [float(x) for x in sd]
        if not sd_list:
            return 0.0, 0.0
        inside_count = sum(1 for x in sd_list if x > 0.0)
        max_depth = max(0.0, max(sd_list))
    return max_depth, float(inside_count) / float(total_pts)


def pair_clip_depth(
    a,
    b,
    *,
    method="auto",
    contact_tol=DEFAULT_CONTACT_TOL_M,
    n_points=300,
    seed=1,
    trimesh_module=None,
):
    """Unified pair penetration measurement supporting ``auto``, ``surface``, ``hull``, and ``box``."""
    if method == "box":
        return box_pair_depth(a, b)
    if method == "hull":
        return hull_pair_depth(a, b, contact_tol=contact_tol)
    if method in ("auto", "surface"):
        return surface_pair_depth(
            a,
            b,
            n_points=n_points,
            seed=seed,
            contact_tol=contact_tol,
            trimesh_module=trimesh_module,
            fallback_non_watertight=True,
        )
    raise ValueError(f"Unknown clipping method: {method!r}")


def evaluate_scene_clipping(
    scenes,
    *,
    min_instances=DEFAULT_MIN_SCENE_INSTANCES,
    min_scenes=1,
    max_pairs_per_scene=DEFAULT_PAIRS_SAMPLE_CAP,
    depth_threshold=DEFAULT_CLIP_DEPTH_M,
    share_threshold=DEFAULT_CLIP_SHARE,
    resting_depth=DEFAULT_CONTACT_TOL_M,
    prop_categories=("props",),
    prop_sink_ratio=DEFAULT_PROP_SINK_RATIO,
    skip_same_actor=True,
    use_transform_groups=False,
    skip_category_pairs=(),
    method="auto",
    coplanar_tol=0.001,
    coplanar_min_triangles=3,
    deadline=None,
    seed=5,
    trimesh_module=None,
):
    """Evaluate 3D render clipping and coplanar overlap rates across one or more scenes.

    Fairness invariant: gating checks actual scene instance counts (``min_instances``)
    and populated scene coverage (``min_scenes``), NEVER overlapping AABB pair counts.
    A clean scene with 0 or fewer than 50 overlapping pairs passes gating with rate ``0.0``.

    Args:
        scenes: Sequence of instance lists, or sequence of ``{"scene": name, "instances": [...]}``
            dicts.
        deadline: Optional ``time.monotonic()`` deadline; returns ``(None, None, facts)`` with
            ``why="time cap"`` if exceeded.

    Returns:
        ``(clip_per_100, coplanar_per_100, facts)`` where rates are ``None`` only when
        gating fails or the deadline expires.
    """
    prop_set = set(prop_categories)
    skip_pairs = {tuple(sorted(p)) for p in skip_category_pairs}
    total_instances = 0
    populated_scenes = 0
    total_clip_pairs = 0.0
    total_coplanar_pairs = 0.0
    family_counts = Counter()
    facts = {
        "instances": 0,
        "overlaps": 0,
        "measured": 0,
        "pairs": 0.0,
        "coplanar_pairs": 0.0,
        "families": {},
        "scenes": [],
        "clip_method": method,
    }

    for scene_idx, scene_item in enumerate(scenes):
        if isinstance(scene_item, dict):
            scene_name = scene_item.get("scene", f"scene_{scene_idx}")
            inst = list(scene_item.get("instances", ()))
        else:
            scene_name = f"scene_{scene_idx}"
            inst = list(scene_item)

        n_scene = len(inst)
        total_instances += n_scene
        if n_scene > 0:
            populated_scenes += 1
        family_counts.update(item.get("family") or item.get("cat") or "unknown" for item in inst)

        groups = group_same_object(inst) if (skip_same_actor and use_transform_groups) else None
        pairs_idx = sweep_aabb_overlaps(inst, skip_same_actor=skip_same_actor, groups=groups)
        total_overlaps = len(pairs_idx)
        facts["overlaps"] += total_overlaps

        if max_pairs_per_scene is not None and total_overlaps > max_pairs_per_scene:
            if np is not None:
                rng = np.random.default_rng(seed)
                chosen = np.sort(rng.choice(total_overlaps, max_pairs_per_scene, replace=False))
                sampled_pairs = pairs_idx[chosen]
            else:
                rng = random.Random(seed)
                chosen = sorted(rng.sample(range(total_overlaps), max_pairs_per_scene))
                sampled_pairs = [pairs_idx[k] for k in chosen]
        else:
            sampled_pairs = pairs_idx

        got_clip = 0
        got_coplanar = 0
        for i, j in sampled_pairs:
            if deadline is not None and time.monotonic() > deadline:
                facts.update(
                    instances=total_instances,
                    families=dict(family_counts),
                    why="time cap",
                )
                return None, None, facts

            a, b = inst[int(i)], inst[int(j)]
            cat_a = a.get("cat", "props")
            cat_b = b.get("cat", "props")
            if skip_pairs and tuple(sorted((cat_a, cat_b))) in skip_pairs:
                continue

            vol_a = _aabb_volume(a["min"], a["max"])
            vol_b = _aabb_volume(b["min"], b["max"])
            small, big = (a, b) if vol_a <= vol_b else (b, a)

            depth, share = pair_clip_depth(
                small,
                big,
                method=method,
                contact_tol=resting_depth,
                trimesh_module=trimesh_module,
            )
            small_h = float(small["max"][2]) - float(small["min"][2])
            small_cat = small.get("cat", "props")
            resting = (
                depth < resting_depth
                or (
                    small_cat in prop_set
                    and small_h > 0.0
                    and depth <= prop_sink_ratio * small_h
                    and share < share_threshold
                )
            )
            if not resting and (depth > depth_threshold or share > share_threshold):
                got_clip += 1
            if coplanar_pair(a, b, tol=coplanar_tol, min_triangles=coplanar_min_triangles):
                got_coplanar += 1

        measured_count = len(sampled_pairs)
        facts["measured"] += measured_count
        scale = (total_overlaps / measured_count) if measured_count else 0.0
        total_clip_pairs += got_clip * scale
        total_coplanar_pairs += got_coplanar * scale
        facts["scenes"].append(
            {
                "scene": scene_name,
                "instances": n_scene,
                "overlaps": total_overlaps,
                "sample_pairs": measured_count,
                "sample_hits": got_clip,
                "coplanar_hits": got_coplanar,
            }
        )

    facts.update(
        instances=total_instances,
        families=dict(family_counts),
        pairs=total_clip_pairs,
        coplanar_pairs=total_coplanar_pairs,
    )

    if total_instances < min_instances or populated_scenes < min_scenes:
        facts["why"] = "insufficient scene sample"
        return None, None, facts

    return (
        100.0 * total_clip_pairs / total_instances,
        100.0 * total_coplanar_pairs / total_instances,
        facts,
    )


# ---------------------------------------------------------------------------
# Building Block 2: Coplanar Z-Fighting & Decoupled Temporal Flicker
# ---------------------------------------------------------------------------

def plane_keys(mesh, tol=0.001, spatial_bin=0.05, *, oriented=True):
    """Quantized triangle plane+position keys for coplanar overlap detection.

    Keys each non-degenerate triangle by unit normal (~1 deg resolution), plane offset
    (quantized to ``tol`` meters), and centroid position (quantized to ``spatial_bin``
    meters). Results are cached on the mesh dict by parameter tuple.
    """
    cache = mesh.setdefault("_plane_keys_cache", {})
    key_cfg = (float(tol), float(spatial_bin), bool(oriented))
    if key_cfg in cache:
        return cache[key_cfg]

    verts_raw = mesh.get("v")
    faces_raw = mesh.get("f")

    if np is not None:
        if verts_raw is None or faces_raw is None or not len(faces_raw):
            empty = np.empty(0, dtype=np.dtype((np.void, np.dtype(np.int64).itemsize * 7)))
            cache[key_cfg] = empty
            return empty
        verts = np.asarray(verts_raw, dtype=float).reshape(-1, 3)
        faces = np.asarray(faces_raw, dtype=np.int64).reshape(-1, 3)
        tri = verts[faces]
        normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        ok = lengths > 1e-9
        if not np.any(ok):
            empty = np.empty(0, dtype=np.dtype((np.void, np.dtype(np.int64).itemsize * 7)))
            cache[key_cfg] = empty
            return empty
        n = normals[ok] / lengths[ok, None]
        if not oriented:
            flip = (n[:, 0] < -1e-9) | (
                (np.abs(n[:, 0]) <= 1e-9)
                & ((n[:, 1] < -1e-9) | ((np.abs(n[:, 1]) <= 1e-9) & (n[:, 2] < 0)))
            )
            n = np.where(flip[:, None], -n, n)
        c = tri[ok].mean(axis=1)
        d = (n * c).sum(axis=1)
        quant = np.column_stack(
            [np.round(n * 57.0), np.round(d / tol), np.round(c / spatial_bin)]
        ).astype(np.int64)
        quant = np.unique(quant, axis=0)
        packed = np.ascontiguousarray(quant).view(
            np.dtype((np.void, quant.dtype.itemsize * 7))
        ).ravel()
        cache[key_cfg] = packed
        return packed

    verts = _as_points_list(verts_raw)
    faces = _as_faces_list(faces_raw)
    keys = set()
    for f0, f1, f2 in faces:
        p0, p1, p2 = verts[f0], verts[f1], verts[f2]
        n = _vec_cross(_vec_sub(p1, p0), _vec_sub(p2, p0))
        ln = _vec_norm(n)
        if ln <= 1e-9:
            continue
        nx, ny, nz = n[0] / ln, n[1] / ln, n[2] / ln
        if not oriented and (
            nx < -1e-9
            or (abs(nx) <= 1e-9 and (ny < -1e-9 or (abs(ny) <= 1e-9 and nz < 0.0)))
        ):
            nx, ny, nz = -nx, -ny, -nz
        cx = (p0[0] + p1[0] + p2[0]) / 3.0
        cy = (p0[1] + p1[1] + p2[1]) / 3.0
        cz = (p0[2] + p1[2] + p2[2]) / 3.0
        d = nx * cx + ny * cy + nz * cz
        keys.add(
            (
                int(round(nx * 57.0)),
                int(round(ny * 57.0)),
                int(round(nz * 57.0)),
                int(round(d / tol)),
                int(round(cx / spatial_bin)),
                int(round(cy / spatial_bin)),
                int(round(cz / spatial_bin)),
            )
        )
    frozen = frozenset(keys)
    cache[key_cfg] = frozen
    return frozen


def coplanar_pair(a, b, tol=0.001, *, min_triangles=3, spatial_bin=0.05, oriented=True):
    """Return ``True`` when two meshes share at least ``min_triangles`` coplanar overlapping bins."""
    fa = a.get("f")
    fb = b.get("f")
    if fa is None or fb is None or len(fa) == 0 or len(fb) == 0:
        return False
    ka = plane_keys(a, tol=tol, spatial_bin=spatial_bin, oriented=oriented)
    kb = plane_keys(b, tol=tol, spatial_bin=spatial_bin, oriented=oriented)
    if np is not None and isinstance(ka, np.ndarray) and isinstance(kb, np.ndarray):
        return len(np.intersect1d(ka, kb, assume_unique=True)) >= min_triangles
    return len(ka & kb) >= min_triangles


def connected_components_count(mask, min_pixels=50):
    """Count 8-connected components in a 2D boolean mask with area >= ``min_pixels``."""
    if np is not None and isinstance(mask, np.ndarray):
        try:
            import cv2

            n_labels, _, stats, _ = cv2.connectedComponentsWithStats(
                mask.astype(np.uint8), connectivity=8
            )
            return int(sum(1 for k in range(1, n_labels) if stats[k, cv2.CC_STAT_AREA] >= min_pixels))
        except ImportError:
            pass

        seen = np.zeros(mask.shape, dtype=bool)
        height, width = mask.shape
        big = 0
        for y0, x0 in zip(*np.nonzero(mask)):
            if seen[y0, x0]:
                continue
            stack = [(int(y0), int(x0))]
            seen[y0, x0] = True
            count = 0
            while stack:
                y, x = stack.pop()
                count += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < height and 0 <= xx < width and mask[yy, xx] and not seen[yy, xx]:
                            seen[yy, xx] = True
                            stack.append((yy, xx))
            if count >= min_pixels:
                big += 1
        return big

    # Pure-Python 2D list fallback
    height = len(mask)
    width = len(mask[0]) if height else 0
    seen = [[False] * width for _ in range(height)]
    big = 0
    for y0 in range(height):
        row = mask[y0]
        for x0 in range(width):
            if not row[x0] or seen[y0][x0]:
                continue
            stack = [(y0, x0)]
            seen[y0][x0] = True
            count = 0
            while stack:
                y, x = stack.pop()
                count += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < height and 0 <= xx < width and mask[yy][xx] and not seen[yy][xx]:
                            seen[yy][xx] = True
                            stack.append((yy, xx))
            if count >= min_pixels:
                big += 1
    return big


def load_png_float(path):
    """Load an image as float RGB array in ``[0.0, 1.0]`` using Pillow."""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise ImportError("Pillow (PIL) is required for default PNG loading; pass a custom load_frame callback.") from exc
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        if np is not None:
            return np.asarray(rgb, dtype=float) / 255.0
        w, h = rgb.size
        pixels = list(rgb.getdata())
        return [
            [(pixels[y * w + x][0] / 255.0, pixels[y * w + x][1] / 255.0, pixels[y * w + x][2] / 255.0) for x in range(w)]
            for y in range(h)
        ]


def _frame_to_luma_255(frame, normalized_input=None):
    """Convert one 2D grayscale or 3D RGB/RGBA frame to 2D luminance on a 0..255 scale."""
    if np is not None:
        arr = np.asarray(frame)
        if arr.ndim == 3:
            luma = arr[..., :3].mean(axis=2)
        elif arr.ndim == 2:
            luma = arr.astype(float)
        else:
            raise ValueError(f"Expected 2D or 3D frame, got shape {arr.shape}")
        if normalized_input is None:
            is_norm = np.issubdtype(arr.dtype, np.floating) and (len(luma) == 0 or float(np.max(luma)) <= 1.0)
        else:
            is_norm = bool(normalized_input)
        return luma.astype(float) * 255.0 if is_norm else luma.astype(float)

    height = len(frame)
    width = len(frame[0]) if height else 0
    out = []
    saw_float = False
    max_val = 0.0
    for y in range(height):
        row_out = []
        for x in range(width):
            px = frame[y][x]
            if isinstance(px, (tuple, list)):
                val = sum(float(c) for c in px[:3]) / min(3, len(px))
                if any(isinstance(c, float) for c in px[:3]):
                    saw_float = True
            else:
                if isinstance(px, float):
                    saw_float = True
                val = float(px)
            if val > max_val:
                max_val = val
            row_out.append(val)
        out.append(row_out)
    is_norm = (saw_float and max_val <= 1.0) if normalized_input is None else bool(normalized_input)
    if is_norm:
        return [[v * 255.0 for v in row] for row in out]
    return out


def detect_sequence_flicker(
    frames,
    *,
    diff_threshold=8.0,
    min_sign_flips=6,
    min_cluster_pixels=50,
    normalized_input=None,
):
    """Detect connected-component temporal sign-flip flicker in one camera frame sequence.

    A pixel counts a sign flip when consecutive frame luminance differences both exceed
    ``diff_threshold`` (on a 0..255 scale) and reverse sign (``d[t] * d[t-1] < 0``).
    A sequence flickers when at least one 8-connected cluster of >= ``min_cluster_pixels``
    pixels exhibits >= ``min_sign_flips`` sign flips.
    """
    if len(frames) < 3:
        return {"flickering": False, "clusters": 0, "flicker_pixels": 0, "max_sign_flips": 0}

    lumas = [_frame_to_luma_255(f, normalized_input=normalized_input) for f in frames]

    if np is not None:
        stack = np.stack(lumas, axis=0)
        diff = np.diff(stack, axis=0)
        sgn = np.sign(diff) * (np.abs(diff) > diff_threshold)
        changes = ((sgn[1:] * sgn[:-1]) < 0).sum(axis=0)
        mask = changes >= min_sign_flips
        clusters = connected_components_count(mask, min_pixels=min_cluster_pixels)
        return {
            "flickering": clusters > 0,
            "clusters": clusters,
            "flicker_pixels": int(np.sum(mask)),
            "max_sign_flips": int(np.max(changes)) if changes.size else 0,
        }

    height = len(lumas[0])
    width = len(lumas[0][0]) if height else 0
    changes = [[0] * width for _ in range(height)]
    for t in range(1, len(lumas) - 1):
        prev_f, curr_f, next_f = lumas[t - 1], lumas[t], lumas[t + 1]
        for y in range(height):
            for x in range(width):
                d0 = curr_f[y][x] - prev_f[y][x]
                d1 = next_f[y][x] - curr_f[y][x]
                if abs(d0) > diff_threshold and abs(d1) > diff_threshold and (d0 * d1) < 0.0:
                    changes[y][x] += 1

    mask = [[changes[y][x] >= min_sign_flips for x in range(width)] for y in range(height)]
    clusters = connected_components_count(mask, min_pixels=min_cluster_pixels)
    flicker_px = sum(1 for row in mask for cell in row if cell)
    max_flips = max((cell for row in changes for cell in row), default=0)
    return {
        "flickering": clusters > 0,
        "clusters": clusters,
        "flicker_pixels": flicker_px,
        "max_sign_flips": max_flips,
    }


def temporal_flicker_sequences(
    sequences,
    *,
    expected_cameras=0,
    min_frames=31,
    diff_threshold=8.0,
    min_sign_flips=6,
    min_cluster_pixels=50,
    normalized_input=None,
):
    """Evaluate temporal flicker share across in-memory camera frame sequences.

    Missing expected cameras (when ``len(valid) < expected_cameras``) count as flickering
    so missing capture output never earns clean credit.
    """
    cams = 0
    bad = 0
    per_camera = []
    for seq in sequences:
        if len(seq) < min_frames:
            continue
        res = detect_sequence_flicker(
            seq[:min_frames],
            diff_threshold=diff_threshold,
            min_sign_flips=min_sign_flips,
            min_cluster_pixels=min_cluster_pixels,
            normalized_input=normalized_input,
        )
        cams += 1
        bad += int(res["flickering"])
        per_camera.append(res)

    missing = max(0, int(expected_cameras) - cams)
    cams += missing
    bad += missing
    if cams == 0:
        return None, {"why": "no flicker frames", "cams": 0, "bad": 0, "missing": 0}
    return bad / cams, {"cams": cams, "bad": bad, "missing": missing, "per_camera": per_camera}


def temporal_flicker_frames(
    qa_dirs,
    *,
    load_frame=None,
    expect_per_dir=0,
    min_frames=31,
    diff_threshold=8.0,
    min_sign_flips=6,
    min_cluster_pixels=50,
    pattern="flk_*_*_*.png",
    normalized_input=None,
):
    """Measure share of flicker cameras containing a connected sign-flip cluster.

    Each directory in ``qa_dirs`` contains camera frame files matching ``pattern``
    grouped by prefix before the final underscore frame index (e.g. ``flk_0_00.png``).
    Missing expected cameras in any directory count as flickering.
    """
    reader = load_frame or load_png_float
    cams = 0
    bad = 0
    missing_total = 0

    for qd in qa_dirs:
        seen = 0
        groups = {}
        for path in Path(qd).glob(pattern):
            parts = path.stem.split("_")
            if len(parts) < 2:
                continue
            try:
                frame_idx = int(parts[-1])
            except ValueError:
                continue
            groups.setdefault("_".join(parts[:-1]), []).append((frame_idx, path))

        for group_key in sorted(groups):
            ordered = [p for _, p in sorted(groups[group_key])][:min_frames]
            if len(ordered) < min_frames:
                continue
            imgs = [reader(p) for p in ordered]
            res = detect_sequence_flicker(
                imgs,
                diff_threshold=diff_threshold,
                min_sign_flips=min_sign_flips,
                min_cluster_pixels=min_cluster_pixels,
                normalized_input=normalized_input,
            )
            cams += 1
            seen += 1
            bad += int(res["flickering"])

        missing = max(0, int(expect_per_dir) - seen)
        cams += missing
        bad += missing
        missing_total += missing

    if cams == 0:
        return None, {"why": "no flicker frames", "cams": 0, "bad": 0, "missing": 0}
    return bad / cams, {"cams": cams, "bad": bad, "missing": missing_total}


def score_level(measure, thresholds, *, lower_is_better=True):
    """Map a scalar measure onto a 5-tier score ``{1.0, 0.75, 0.5, 0.25, 0.0}``.

    ``thresholds`` is a mapping with keys ``"one"``, ``"half"``, and ``"zero"``.
    Returns ``0.0`` if ``measure is None`` or ``thresholds`` is empty.
    """
    if measure is None or not thresholds:
        return 0.0
    m = float(measure) if lower_is_better else -float(measure)
    if lower_is_better:
        one, half, zero = float(thresholds["one"]), float(thresholds["half"]), float(thresholds["zero"])
    else:
        one, half, zero = -float(thresholds["one"]), -float(thresholds["half"]), -float(thresholds["zero"])
    if m <= one:
        return 1.0
    if m >= zero:
        return 0.0
    if m <= half:
        return 0.75 if m <= (one + half) / 2.0 else 0.5
    return 0.25


def combine_flicker_report(
    camera_flicker_share,
    flicker_thresholds,
    *,
    coplanar_per_100=None,
    coplanar_thresholds=None,
    details=None,
):
    """Combine temporal flicker and optional coplanar geometry into a decoupled report.

    Fairness invariant: when ``coplanar_per_100 is None`` (e.g. no mesh dump or no
    coplanar geometry probe available), the coplanar cap is skipped and NEVER zeros
    out or suppresses a valid temporal flicker measurement.
    """
    flicker_level = (
        score_level(camera_flicker_share, flicker_thresholds, lower_is_better=True)
        if camera_flicker_share is not None
        else None
    )
    coplanar_level = (
        score_level(coplanar_per_100, coplanar_thresholds, lower_is_better=True)
        if (coplanar_per_100 is not None and coplanar_thresholds)
        else None
    )

    if flicker_level is None:
        final_level = 0.0
    elif coplanar_level is not None:
        final_level = min(flicker_level, coplanar_level)
    else:
        final_level = flicker_level

    return {
        "level": final_level,
        "flicker_level": flicker_level,
        "coplanar_level": coplanar_level,
        "camera_flicker_share": camera_flicker_share,
        "coplanar_per_100": coplanar_per_100,
        "coplanar_applied": coplanar_level is not None,
        "details": dict(details) if details else {},
    }


# ---------------------------------------------------------------------------
# Building Block 3: Adjacent-Sample UI Placeholder & OCR Normalizer
# ---------------------------------------------------------------------------

STRICT_PLACEHOLDER_PATTERN = re.compile(r"\b(?:TODO|TBD|FIXME|NULL|NaN)\b", re.IGNORECASE)

_DASH_ONLY_PATTERN = r"^\s*[-–—]{1,3}\s*$"
_BARE_UNIT_TRAILING_PATTERN = r"(?<![\d.])\s(?:%|cm|m/s)\s*$"
_BARE_UNIT_LINE_PATTERN = r"^\s*(?:%|cm|m/s)\s*$"

_COMMON_PLACEHOLDER_RAW = (
    r"\bTODO\b",
    r"\bTBD\b",
    r"\bFIXME\b",
    r"\blorem\b",
    r"^\s*None\s*$",
    r"\bNULL\b",
    r"\bnan\b",
    r"\bN/A\b",
    r"\{\d+\}",
    r"%[ds]",
    r"\b(?:LOC|STR)_[A-Z0-9_]+",
    r"(?:^|[^\d\s.,])\s*(?:m3|m³|m\^3)(?!\w)",
    r"\b0\s*/\s*0\b",
)

WIDGET_PLACEHOLDER_PATTERNS = tuple(
    re.compile(pat, re.IGNORECASE)
    for pat in (
        *_COMMON_PLACEHOLDER_RAW,
        _DASH_ONLY_PATTERN,
        _BARE_UNIT_TRAILING_PATTERN,
        _BARE_UNIT_LINE_PATTERN,
    )
)

# OCR frequently reads drawn HUD bars, progress dividers, and edges as dashes or stray
# unit symbols. OCR therefore matches word-like / structured placeholders only.
OCR_PLACEHOLDER_PATTERNS = tuple(
    re.compile(pat, re.IGNORECASE) for pat in _COMMON_PLACEHOLDER_RAW
)

_OCR_O_ZERO_UNIT_RE = re.compile(
    r"(?<![\w./])[Oo](?=\s*(?:%|(?:cm|m/s|m3|m³|m\^3)(?!\w)))"
)
_OCR_UNIT_SPACE_RE = re.compile(
    r"(?<=\d)\s+(?=(?:%|(?:cm|m/s|m3|m³|m\^3)(?!\w)))"
)
_HAS_ALNUM_RE = re.compile(r"[^\W_]")


def normalize_ocr_line(line):
    """Normalize common OCR digit/unit confusions on a single line.

    Rewrites a standalone ``O``/``o`` immediately preceding a measurement unit
    (``%``, ``cm``, ``m/s``, ``m3``, ``m³``, ``m^3``) into ``0`` and collapses
    multi-space gaps between a digit and its unit. Never mutates normal words
    or widget-tree strings.
    """
    s = line.strip()
    s = _OCR_O_ZERO_UNIT_RE.sub("0", s)
    s = _OCR_UNIT_SPACE_RE.sub(" ", s)
    return s


def normalize_ocr_text(text):
    """Apply :func:`normalize_ocr_line` across every line of an OCR text block."""
    return "\n".join(normalize_ocr_line(ln) for ln in text.splitlines())


def is_strict_placeholder(text):
    """Return ``True`` if ``text`` contains a severe placeholder token banned at any share."""
    return bool(STRICT_PLACEHOLDER_PATTERN.search(text))


def find_placeholders(text, *, source="widget", patterns=None, max_len=60):
    """Extract placeholder lines from widget-tree text or OCR text.

    Args:
        text: Multi-line text sample.
        source: ``"widget"`` (default) or ``"ocr"``. For ``"ocr"``, symbol-only lines
            (drawn HUD bars/dividers such as ``---``, ``===``, ``|||``) are ignored,
            ``O``/``0`` unit normalization is applied, and ``OCR_PLACEHOLDER_PATTERNS``
            are used unless custom ``patterns`` are supplied.
    """
    if source not in ("widget", "ocr"):
        raise ValueError(f"Unsupported placeholder source: {source!r}")
    use_ocr = source == "ocr"
    active_patterns = patterns if patterns is not None else (
        OCR_PLACEHOLDER_PATTERNS if use_ocr else WIDGET_PLACEHOLDER_PATTERNS
    )
    out = set()
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if not s:
            continue
        if use_ocr:
            if not _HAS_ALNUM_RE.search(s):
                continue
            s = normalize_ocr_line(s)
        if any(pat.search(s) for pat in active_patterns):
            out.add(s[:max_len])
    return out


def run_tesseract_ocr(path, *, timeout=60, strict_errors=False):
    """Run ``tesseract`` on an image file (PSM 11).

    When ``strict_errors`` is False (default), returns ``""`` if ``tesseract`` is
    missing or fails. When True, raises ``RuntimeError`` so callers can distinguish
    missing OCR tools from genuinely blank frames.
    """
    exe = shutil.which("tesseract")
    if not exe:
        if strict_errors:
            raise RuntimeError("tesseract executable not found")
        return ""
    try:
        proc = subprocess.run(
            [exe, str(path), "stdout", "--psm", "11"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError, UnicodeError) as exc:
        if strict_errors:
            raise RuntimeError(f"OCR capture failed for {path}") from exc
        return ""
    if proc.returncode != 0:
        if strict_errors:
            raise RuntimeError(f"OCR returned exit code {proc.returncode} for {path}")
        return ""
    return proc.stdout


def evaluate_placeholder_samples(
    widget_streams=(),
    ocr_streams=(),
    *,
    min_share=0.01,
    widget_patterns=None,
    ocr_patterns=None,
):
    """Evaluate UI placeholder defects across ordered widget and OCR text streams.

    Rules:
    - Each stream is an ordered sequence of text samples from one run/channel.
      Empty or symbol-only OCR samples break adjacency so non-consecutive frames
      cannot accidentally pair.
    - Regular placeholders require two consecutive samples in the same stream to
      reject single-frame transient OCR noise, and are excused into ``passing``
      when their frame share is strictly below ``min_share``.
    - Severe strict placeholders (``TODO``, ``TBD``, ``FIXME``, ``NULL``, ``NaN``)
      are banned at ANY frame share, including a single sample, and are never
      excused into ``passing``.

    Returns:
        ``(level, detail_dict)`` where ``level`` is in ``{1.0, 0.75, 0.5, 0.25, 0.0}``
        or ``None`` if no usable evidence exists.
    """
    total = 0
    adjacent_hits = {}
    strict_hits = {}
    usable = False
    channel_counts = {"widget": 0, "ocr": 0}

    channel_specs = (
        ("widget", widget_streams, widget_patterns),
        ("ocr", ocr_streams, ocr_patterns),
    )

    for source, streams, custom_patterns in channel_specs:
        for stream in streams:
            previous_regular = None
            for raw_text in stream:
                if raw_text is None:
                    previous_regular = None
                    continue
                text = str(raw_text)
                if not text.strip():
                    previous_regular = None
                    continue
                if source == "ocr" and not _HAS_ALNUM_RE.search(text):
                    previous_regular = None
                    continue

                found = find_placeholders(text, source=source, patterns=custom_patterns)
                strict_now = {s for s in found if is_strict_placeholder(s)}
                regular_now = found - strict_now

                channel_counts[source] += 1
                total += 1

                for token in strict_now:
                    strict_hits[token] = strict_hits.get(token, 0) + 1

                if previous_regular is not None:
                    usable = True
                    for token in regular_now & previous_regular:
                        adjacent_hits[token] = adjacent_hits.get(token, 0) + 1
                previous_regular = regular_now

    if total == 0:
        return None, {"why": "no samples", "channels": channel_counts}

    passing = {
        s: c
        for s, c in adjacent_hits.items()
        if (c / total) < min_share and not is_strict_placeholder(s)
    }
    active_regular = {s: c for s, c in adjacent_hits.items() if s not in passing}
    combined_hits = dict(active_regular)
    for token, count in strict_hits.items():
        combined_hits[token] = combined_hits.get(token, 0) + count

    if not usable and not combined_hits:
        return None, {"why": "no adjacent text evidence", "channels": channel_counts, "samples": total}

    share = sum(combined_hits.values()) / total
    n_unique = len(combined_hits)
    if n_unique == 0:
        lvl = 1.0
    elif n_unique == 1 and share < 0.10:
        lvl = 0.75
    elif n_unique <= 2 or share < 0.25:
        lvl = 0.5
    elif n_unique <= 4:
        lvl = 0.25
    else:
        lvl = 0.0

    return lvl, {
        "samples": total,
        "channels": channel_counts,
        "strings": sorted(combined_hits)[:10],
        "strict_strings": sorted(strict_hits)[:10],
        "share": share,
        "passing": sorted(passing)[:10],
    }


def evaluate_placeholder_dirs(
    dirs,
    *,
    ocr_fn=None,
    viewport=(1200, 675),
    min_share=0.01,
    texts_filename="texts.jsonl",
    frame_pattern="frame_*.png",
):
    """Evaluate placeholder defects from run directories containing ``texts.jsonl`` and frames.

    Filters out off-screen widget entries when ``rect`` ``[x, y, w, h]`` is present
    and preserves stream adjacency breaks on damaged JSON lines.
    """
    vp_w, vp_h = viewport
    widget_streams = []
    ocr_streams = []

    for run_dir in map(Path, dirs):
        w_stream = []
        texts_path = run_dir / texts_filename
        if texts_path.is_file():
            with texts_path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                        visible = []
                        for item in row["texts"]:
                            if "rect" in item:
                                x, y, w, h = item["rect"]
                                if w <= 0 or h <= 0 or x + w <= 0 or y + h <= 0 or x >= vp_w or y >= vp_h:
                                    continue
                            visible.append(item["text"])
                        w_stream.append("\n".join(visible))
                    except (KeyError, TypeError, ValueError):
                        w_stream.append(None)  # break adjacency at a damaged record
        if w_stream:
            widget_streams.append(w_stream)

        frames = sorted(run_dir.glob(frame_pattern))
        if frames:
            reader = ocr_fn or run_tesseract_ocr
            ocr_streams.append([reader(frame) for frame in frames])

    return evaluate_placeholder_samples(
        widget_streams=widget_streams,
        ocr_streams=ocr_streams,
        min_share=min_share,
    )
