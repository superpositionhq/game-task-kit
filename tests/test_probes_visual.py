"""Deterministic unit tests for probes_visual.py (clipping, z-fighting/flicker, UI/OCR placeholders)."""
import json
from pathlib import Path
import random
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"))
import probes_visual as pv


def _cube_instance(lo, hi, *, cat="props", actor=None, family=None, loc=None, quat=None, uncertainty=None):
    """Build a closed unit-topology axis-aligned box mesh instance in meter space."""
    x0, y0, z0 = (float(c) for c in lo)
    x1, y1, z1 = (float(c) for c in hi)
    verts = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),  # bottom (-z)
        (4, 5, 6), (4, 6, 7),  # top (+z)
        (0, 1, 5), (0, 5, 4),  # front (-y)
        (2, 3, 7), (2, 7, 6),  # back (+y)
        (0, 4, 7), (0, 7, 3),  # left (-x)
        (1, 2, 6), (1, 6, 5),  # right (+x)
    ]
    inst = {
        "cat": cat,
        "family": family or cat,
        "actor": actor,
        "min": (x0, y0, z0),
        "max": (x1, y1, z1),
        "v": verts,
        "f": faces,
        "_uncertainty": uncertainty,
    }
    if loc is not None:
        inst["loc"] = loc
    if quat is not None:
        inst["quat"] = quat
    return inst


def _coplanar_grid_mesh(z, *, n_cells=2, x0=0.0, y0=0.0, cell_size=0.2, flip_normal=False):
    """Build a flat horizontal triangle grid at height z with 2 * n_cells^2 triangles."""
    verts = []
    for j in range(n_cells + 1):
        for i in range(n_cells + 1):
            verts.append((x0 + i * cell_size, y0 + j * cell_size, float(z)))
    faces = []
    stride = n_cells + 1
    for j in range(n_cells):
        for i in range(n_cells):
            v00 = j * stride + i
            v10 = v00 + 1
            v01 = v00 + stride
            v11 = v01 + 1
            if flip_normal:
                faces.append((v00, v11, v10))
                faces.append((v00, v01, v11))
            else:
                faces.append((v00, v10, v11))
                faces.append((v00, v11, v01))
    xs = [p[0] for p in verts]
    ys = [p[1] for p in verts]
    return {
        "cat": "buildings",
        "actor": None,
        "min": (min(xs), min(ys), float(z) - 0.005),
        "max": (max(xs), max(ys), float(z) + 0.005),
        "v": verts,
        "f": faces,
    }


def _brute_force_overlaps(instances, skip_same_actor=True):
    pairs = []
    n = len(instances)
    for i in range(n):
        alo, ahi = instances[i]["min"], instances[i]["max"]
        act_i = instances[i].get("actor") or ""
        for j in range(i + 1, n):
            act_j = instances[j].get("actor") or ""
            if skip_same_actor and act_i and act_i == act_j:
                continue
            blo, bhi = instances[j]["min"], instances[j]["max"]
            if all(min(ahi[k], bhi[k]) > max(alo[k], blo[k]) for k in range(3)):
                pairs.append((i, j))
    return pairs


def _make_flicker_frames(height=20, width=20, n_frames=31, rect=(4, 4, 10, 6), delta=20, base=120, as_float_rgb=False):
    """Generate a synthetic camera sequence with an optional alternating rectangle."""
    frames = []
    rx, ry, rw, rh = rect if rect is not None else (0, 0, 0, 0)
    for t in range(n_frames):
        offset = delta if (t % 2 == 0) else -delta
        frame = []
        for y in range(height):
            row = []
            for x in range(width):
                val = base + (offset if (rx <= x < rx + rw and ry <= y < ry + rh) else 0)
                if as_float_rgb:
                    fval = val / 255.0
                    row.append((fval, fval, fval))
                else:
                    row.append(val)
            frame.append(row)
        frames.append(frame)
    return frames


class TestMeshClipping(unittest.TestCase):
    def test_sweep_aabb_matches_brute_force_numpy_and_python(self):
        rng = random.Random(42)
        instances = []
        actors = ["", "", "actor_a", "actor_b", "actor_c"]
        for idx in range(140):
            # Include deliberate X ties and touching boundaries
            x0 = rng.choice([0.0, 1.0, 2.0, rng.uniform(0.0, 15.0)])
            y0 = rng.uniform(0.0, 15.0)
            z0 = rng.uniform(0.0, 5.0)
            dx = rng.uniform(0.5, 2.5)
            dy = rng.uniform(0.5, 2.5)
            dz = rng.uniform(0.5, 2.0)
            instances.append(
                {
                    "min": (x0, y0, z0),
                    "max": (x0 + dx, y0 + dy, z0 + dz),
                    "actor": actors[idx % len(actors)],
                }
            )
        # Add exact touching-only pair (must NOT overlap)
        instances.append({"min": (50.0, 0.0, 0.0), "max": (51.0, 1.0, 1.0), "actor": ""})
        instances.append({"min": (51.0, 0.0, 0.0), "max": (52.0, 1.0, 1.0), "actor": ""})

        expected = _brute_force_overlaps(instances, skip_same_actor=True)
        got_default = [tuple(int(x) for x in pair) for pair in pv.sweep_aabb_overlaps(instances, block_size=7)]
        self.assertEqual(got_default, expected)

        with patch.object(pv, "np", None):
            got_py = pv.sweep_aabb_overlaps(instances)
            self.assertEqual(got_py, expected)

        expected_all = _brute_force_overlaps(instances, skip_same_actor=False)
        got_all = [tuple(int(x) for x in pair) for pair in pv.sweep_aabb_overlaps(instances, skip_same_actor=False)]
        self.assertEqual(got_all, expected_all)

    def test_group_same_object_merges_actor_and_transform(self):
        a = _cube_instance((0, 0, 0), (1, 1, 1), actor="tree_1", loc=(100.0, 200.0, 0.0), quat=(0, 0, 0, 1))
        b = _cube_instance((0.2, 0.2, 0.2), (1.2, 1.2, 1.2), actor=None, loc=(100.2, 199.8, 0.0), quat=(0, 0, 0, 1))
        c = _cube_instance((0.3, 0.3, 0.3), (1.3, 1.3, 1.3), actor="other", loc=(500.0, 500.0, 0.0), quat=(0, 0, 0, 1))
        groups = pv.group_same_object([a, b, c])
        self.assertEqual(groups[0], groups[1])
        self.assertNotEqual(groups[0], groups[2])
        pairs = [tuple(int(x) for x in p) for p in pv.sweep_aabb_overlaps([a, b, c], groups=groups)]
        self.assertEqual(pairs, [(0, 2), (1, 2)])

    def test_aabb_point_prefilter_exactness_and_signed_distance_mock(self):
        # Points outside box must be discarded before signed_distance is called.
        pts = [(-1.0, 0.5, 0.5), (0.5, 0.5, 0.5), (0.9, 0.2, 0.8), (2.5, 0.5, 0.5)]
        kept = pv.filter_points_in_aabb(pts, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        self.assertEqual(len(kept), 2)
        with patch.object(pv, "np", None):
            self.assertEqual(
                pv.filter_points_in_aabb(pts, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)),
                [(0.5, 0.5, 0.5), (0.9, 0.2, 0.8)],
            )

        calls = []

        class FakeMesh:
            def __init__(self, v, f, process=False):
                self.is_watertight = True

        def fake_signed_distance(mesh, query_pts):
            calls.append(len(query_pts))
            # Every point inside box gets +0.25 m depth
            return [0.25] * len(query_pts)

        fake_trimesh = SimpleNamespace(
            Trimesh=FakeMesh,
            proximity=SimpleNamespace(signed_distance=fake_signed_distance),
        )

        # Disjoint cube: AABB pre-filter eliminates all 300 points; signed_distance is never called.
        cube_a = _cube_instance((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        cube_far = _cube_instance((5.0, 0.0, 0.0), (6.0, 1.0, 1.0))
        depth, share = pv.surface_pair_depth(cube_a, cube_far, n_points=300, trimesh_module=fake_trimesh)
        self.assertEqual((depth, share), (0.0, 0.0))
        self.assertEqual(calls, [])

        # Partial overlap: only in-box points are queried, share is normalized by all 300 points.
        cube_b = _cube_instance((0.5, 0.0, 0.0), (1.5, 1.0, 1.0))
        depth, share = pv.surface_pair_depth(cube_a, cube_b, n_points=300, trimesh_module=fake_trimesh)
        self.assertEqual(len(calls), 1)
        self.assertGreater(calls[0], 0)
        self.assertLess(calls[0], 300)
        self.assertAlmostEqual(depth, 0.25)
        self.assertAlmostEqual(share, calls[0] / 300.0)

    def test_non_watertight_mesh_falls_back_to_hull_depth(self):
        signed_distance_called = []

        class OpenFoliageMesh:
            def __init__(self, v, f, process=False):
                self.is_watertight = False

        def fail_if_called(mesh, pts):
            signed_distance_called.append(True)
            raise AssertionError("signed_distance must not be called on non-watertight meshes")

        fake_trimesh = SimpleNamespace(
            Trimesh=OpenFoliageMesh,
            proximity=SimpleNamespace(signed_distance=fail_if_called),
        )

        # Open shell foliage/tree vs penetrating crate
        crate = _cube_instance((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        open_tree = _cube_instance((0.4, 0.0, 0.0), (1.4, 1.0, 1.0))
        # Remove top faces so it's genuinely open geometry
        open_tree["f"] = open_tree["f"][:10]

        depth, share = pv.surface_pair_depth(crate, open_tree, trimesh_module=fake_trimesh)
        self.assertEqual(signed_distance_called, [])
        self.assertAlmostEqual(depth, 0.6, places=5)
        self.assertGreater(share, 0.0)

        # Pure-Python path produces identical depth and share
        with patch.object(pv, "np", None):
            crate2 = _cube_instance((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
            open_tree2 = _cube_instance((0.4, 0.0, 0.0), (1.4, 1.0, 1.0))
            open_tree2["f"] = open_tree2["f"][:10]
            depth_py, share_py = pv.hull_pair_depth(crate2, open_tree2)
            self.assertAlmostEqual(depth_py, depth, places=5)
            self.assertAlmostEqual(share_py, share, places=5)

    def test_separating_axis_disproves_false_aabb_overlap(self):
        # Two diagonal planar sheets whose AABBs overlap strongly, yet vertices are separated along (1, -1, 0)
        sheet_a = {
            "min": (0.0, 0.0, 0.0),
            "max": (1.0, 1.0, 1.0),
            "v": [(0.0, 0.2, 0.0), (0.8, 1.0, 0.0), (0.0, 0.2, 1.0), (0.8, 1.0, 1.0)],
            "f": [(0, 1, 2), (1, 3, 2)],
            "_uncertainty": 0.005,
        }
        sheet_b = {
            "min": (0.0, 0.0, 0.0),
            "max": (1.0, 1.0, 1.0),
            "v": [(0.2, 0.0, 0.0), (1.0, 0.8, 0.0), (0.2, 0.0, 1.0), (1.0, 0.8, 1.0)],
            "f": [(0, 1, 2), (1, 3, 2)],
            "_uncertainty": 0.005,
        }
        self.assertTrue(pv.separated_by_axis(sheet_a, sheet_b))
        self.assertEqual(pv.box_pair_depth(sheet_a, sheet_b), (0.0, 0.0))
        depth, share = pv.hull_pair_depth(sheet_a, sheet_b)
        self.assertEqual((depth, share), (0.0, 0.0))

        # Without explicit uncertainty, separated_by_axis must conservatively return False
        sheet_c = dict(sheet_a, _uncertainty=None)
        sheet_c.pop("_extent", None)
        self.assertFalse(pv.separated_by_axis(sheet_c, sheet_b))

        # Pure-Python separating-axis check matches
        with patch.object(pv, "np", None):
            sa = dict(sheet_a)
            sb = dict(sheet_b)
            sa.pop("_extent", None)
            sb.pop("_extent", None)
            self.assertTrue(pv.separated_by_axis(sa, sb))

    def test_clean_scene_with_zero_or_few_overlaps_is_not_penalized(self):
        # 120 disjoint instances across 2 scenes -> 0 overlapping pairs (< 50!).
        # Proper scene-instance gating MUST score 0.0, NEVER return None.
        scene_a = [_cube_instance((i * 3.0, 0.0, 0.0), (i * 3.0 + 1.0, 1.0, 1.0)) for i in range(60)]
        scene_b = [_cube_instance((i * 3.0, 10.0, 0.0), (i * 3.0 + 1.0, 11.0, 1.0)) for i in range(60)]

        clip_rate, cop_rate, facts = pv.evaluate_scene_clipping(
            [scene_a, scene_b], min_instances=100, min_scenes=2, method="hull"
        )
        self.assertEqual(clip_rate, 0.0)
        self.assertEqual(cop_rate, 0.0)
        self.assertEqual(facts["instances"], 120)
        self.assertEqual(facts["overlaps"], 0)
        self.assertNotIn("why", facts)

        # Scene with only 2 overlapping pairs (still < 50 overlaps!), 1 deep clip + 1 resting contact.
        scene_c = [_cube_instance((i * 3.0, 0.0, 0.0), (i * 3.0 + 1.0, 1.0, 1.0)) for i in range(100)]
        # Deep clip with instance 0
        scene_c.append(_cube_instance((0.3, 0.0, 0.0), (1.3, 1.0, 1.0), cat="buildings"))
        # Resting contact (< 0.02 m) with instance 1
        scene_c.append(_cube_instance((3.99, 0.0, 0.0), (4.99, 1.0, 1.0), cat="buildings"))

        clip_rate2, cop_rate2, facts2 = pv.evaluate_scene_clipping(
            [scene_c], min_instances=100, min_scenes=1, method="hull"
        )
        self.assertIsNotNone(clip_rate2)
        self.assertEqual(facts2["overlaps"], 2)
        self.assertAlmostEqual(clip_rate2, 100.0 * 1.0 / 102.0, places=5)
        self.assertEqual(cop_rate2, 0.0)

        # Insufficient instances or scene coverage DOES gate properly
        small_clip, small_cop, small_facts = pv.evaluate_scene_clipping(
            [scene_a], min_instances=100, min_scenes=2, method="hull"
        )
        self.assertIsNone(small_clip)
        self.assertIsNone(small_cop)
        self.assertEqual(small_facts["why"], "insufficient scene sample")

    def test_prop_sink_exemption_and_deadline_cap(self):
        # Tall prop (1x1x5, bottom area 1/22 < 5% share) sunk 0.08 m (<= 10% height) is exempt
        ground_slab = _cube_instance((0.0, 0.0, 0.0), (10.0, 10.0, 1.0), cat="buildings")
        sunk_rock = _cube_instance((1.0, 1.0, 0.92), (2.0, 2.0, 5.92), cat="props")
        clip_rate, _, facts = pv.evaluate_scene_clipping(
            [[ground_slab, sunk_rock]], min_instances=2, min_scenes=1, method="hull"
        )
        self.assertEqual(clip_rate, 0.0)
        self.assertEqual(facts["pairs"], 0.0)

        # Identical geometry as a non-prop ("buildings") is NOT exempt
        sunk_pillar = _cube_instance((1.0, 1.0, 0.92), (2.0, 2.0, 5.92), cat="buildings")
        clip_non_prop, _, _ = pv.evaluate_scene_clipping(
            [[ground_slab, sunk_pillar]], min_instances=2, min_scenes=1, method="hull"
        )
        self.assertGreater(clip_non_prop, 0.0)

        # Expired deadline returns unmeasured time cap
        c_rate, p_rate, cap_facts = pv.evaluate_scene_clipping(
            [[ground_slab, sunk_rock]], min_instances=2, min_scenes=1, method="hull", deadline=time.monotonic() - 1.0
        )
        self.assertIsNone(c_rate)
        self.assertIsNone(p_rate)
        self.assertEqual(cap_facts["why"], "time cap")

    def test_load_mesh_instances_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "scene.jsonl"
            mesh_row = {
                "t": "mesh",
                "mesh": "SM_Crate",
                "verts": 3,
                "tris": 1,
                "v": [0.0, 0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 100.0, 0.0],
                "i": [0, 1, 2],
            }
            inst_row = {
                "t": "inst",
                "mesh": "SM_Crate",
                "comp": "StaticMeshComponent",
                "actor_name": "Crate_1",
                "loc": [200.0, 0.0, 0.0],
                "quat": [0.0, 0.0, 0.0, 1.0],
                "scale": [1.0, 1.0, 1.0],
                "min": [200.0, 0.0, 0.0],
                "max": [300.0, 100.0, 10.0],
            }
            dump.write_text(json.dumps(mesh_row) + "\n" + json.dumps(inst_row) + "\n", encoding="utf-8")

            loaded = pv.load_mesh_instances(dump, classify=lambda name: "buildings")
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["actor"], "Crate_1")
            self.assertIsNotNone(loaded[0]["_uncertainty"])
            self.assertAlmostEqual(float(loaded[0]["min"][0]), 2.0)

            with patch.object(pv, "np", None):
                loaded_py = pv.load_mesh_instances(dump, classify=lambda name: "buildings")
                self.assertEqual(len(loaded_py), 1)
                self.assertAlmostEqual(loaded_py[0]["min"][0], 2.0)
                self.assertAlmostEqual(loaded_py[0]["_uncertainty"], loaded[0]["_uncertainty"], places=9)


class TestCoplanarAndTemporalFlicker(unittest.TestCase):
    def test_coplanar_pair_detection_and_cache_isolation(self):
        a = _coplanar_grid_mesh(z=1.0, n_cells=2)
        b_same = _coplanar_grid_mesh(z=1.0002, n_cells=2)
        b_far = _coplanar_grid_mesh(z=1.01, n_cells=2)
        b_flipped = _coplanar_grid_mesh(z=1.0, n_cells=2, flip_normal=True)
        b_small = _coplanar_grid_mesh(z=1.0, n_cells=1)  # only 2 triangles (< 3)

        self.assertTrue(pv.coplanar_pair(a, b_same, tol=0.001))
        self.assertFalse(pv.coplanar_pair(a, b_far, tol=0.001))
        self.assertFalse(pv.coplanar_pair(a, b_flipped, tol=0.001, oriented=True))
        self.assertTrue(pv.coplanar_pair(a, b_flipped, tol=0.001, oriented=False))
        self.assertFalse(pv.coplanar_pair(a, b_small, tol=0.001, min_triangles=3))

        # Different tolerance must not reuse stale plane_keys cache
        self.assertTrue(pv.coplanar_pair(a, b_far, tol=0.02))

        # Pure-Python path agrees identically
        with patch.object(pv, "np", None):
            a_py = _coplanar_grid_mesh(z=1.0, n_cells=2)
            b_py = _coplanar_grid_mesh(z=1.0002, n_cells=2)
            b_far_py = _coplanar_grid_mesh(z=1.01, n_cells=2)
            self.assertTrue(pv.coplanar_pair(a_py, b_py, tol=0.001))
            self.assertFalse(pv.coplanar_pair(a_py, b_far_py, tol=0.001))

    def test_connected_components_8_connectivity(self):
        # Diagonal chain of 5 pixels is 1 component under 8-connectivity
        grid = [[False] * 6 for _ in range(6)]
        for k in range(5):
            grid[k][k] = True
        # Plus an isolated 2-pixel island
        grid[0][4] = True
        grid[0][5] = True

        self.assertEqual(pv.connected_components_count(grid, min_pixels=5), 1)
        self.assertEqual(pv.connected_components_count(grid, min_pixels=2), 2)
        if pv.np is not None:
            arr = pv.np.asarray(grid, dtype=bool)
            self.assertEqual(pv.connected_components_count(arr, min_pixels=5), 1)
            self.assertEqual(pv.connected_components_count(arr, min_pixels=2), 2)

    def test_temporal_flicker_sign_flips_and_noise_rejection(self):
        # 10x6 = 60 pixels alternating +/-20 across 31 frames -> flickering cluster detected
        flicker_seq = _make_flicker_frames(rect=(4, 4, 10, 6), delta=20, as_float_rgb=True)
        res = pv.detect_sequence_flicker(flicker_seq)
        self.assertTrue(res["flickering"])
        self.assertEqual(res["clusters"], 1)
        self.assertEqual(res["flicker_pixels"], 60)

        # Pure-Python fallback matches
        with patch.object(pv, "np", None):
            res_py = pv.detect_sequence_flicker(flicker_seq)
            self.assertEqual(res_py, res)

        # Below cluster size threshold (4x4 = 16 < 50 px) -> not flickering
        tiny_seq = _make_flicker_frames(rect=(2, 2, 4, 4), delta=20, as_float_rgb=False)
        self.assertFalse(pv.detect_sequence_flicker(tiny_seq)["flickering"])

        # Sub-threshold oscillation (+/-3 -> step 6 <= 8) -> not flickering
        subtle_seq = _make_flicker_frames(rect=(4, 4, 10, 6), delta=3, as_float_rgb=False)
        self.assertFalse(pv.detect_sequence_flicker(subtle_seq)["flickering"])

        # Monotonic brightness ramp (large diffs, zero sign flips!) -> not flickering
        ramp_seq = [[[min(255, t * 8) for _ in range(20)] for _ in range(20)] for t in range(31)]
        ramp_res = pv.detect_sequence_flicker(ramp_seq)
        self.assertFalse(ramp_res["flickering"])
        self.assertEqual(ramp_res["max_sign_flips"], 0)

    def test_temporal_flicker_frames_dir_and_missing_camera_penalty(self):
        clean_seq = _make_flicker_frames(rect=None, as_float_rgb=True)
        bad_seq = _make_flicker_frames(rect=(2, 2, 10, 6), delta=25, as_float_rgb=True)
        store = {}

        with tempfile.TemporaryDirectory() as tmp:
            qa = Path(tmp)
            for idx in range(31):
                p = qa / f"flk_map0_cam0_{idx:02d}.png"
                p.write_bytes(b"")
                store[p] = clean_seq[idx]
            # 1 clean camera out of 1 -> 0.0
            share, info = pv.temporal_flicker_frames([qa], load_frame=store.__getitem__, expect_per_dir=1)
            self.assertEqual(share, 0.0)
            self.assertEqual(info["cams"], 1)
            self.assertEqual(info["bad"], 0)

            # Expecting 2 cameras when only 1 clean camera exists -> missing camera counts as flickering (1/2)
            share_miss, info_miss = pv.temporal_flicker_frames([qa], load_frame=store.__getitem__, expect_per_dir=2)
            self.assertAlmostEqual(share_miss, 0.5)
            self.assertEqual(info_miss["missing"], 1)

            # Add second camera that genuinely flickers -> 1/2 = 0.5, missing=0
            for idx in range(31):
                p = qa / f"flk_map0_cam1_{idx:02d}.png"
                p.write_bytes(b"")
                store[p] = bad_seq[idx]
            share_two, info_two = pv.temporal_flicker_frames([qa], load_frame=store.__getitem__, expect_per_dir=2)
            self.assertAlmostEqual(share_two, 0.5)
            self.assertEqual(info_two["missing"], 0)

    def test_decoupled_flicker_report_preserves_flicker_when_coplanar_is_none(self):
        flicker_lines = {"one": 0.0, "half": 0.25, "zero": 0.5}
        coplanar_lines = {"one": 1.0, "half": 5.0, "zero": 10.0}

        # Missing coplanar geometry (coplanar=None) MUST NEVER zero out valid temporal flicker!
        report_no_cop = pv.combine_flicker_report(
            0.0,
            flicker_lines,
            coplanar_per_100=None,
            coplanar_thresholds=coplanar_lines,
            details={"cams": 12, "bad": 0},
        )
        self.assertEqual(report_no_cop["level"], 1.0)
        self.assertEqual(report_no_cop["flicker_level"], 1.0)
        self.assertIsNone(report_no_cop["coplanar_level"])
        self.assertFalse(report_no_cop["coplanar_applied"])

        # Partial temporal flicker with coplanar=None still preserves partial temporal level
        report_partial = pv.combine_flicker_report(
            0.25, flicker_lines, coplanar_per_100=None, coplanar_thresholds=coplanar_lines
        )
        self.assertEqual(report_partial["level"], 0.5)

        # When coplanar IS measured and severe, cap applies cleanly
        report_capped = pv.combine_flicker_report(
            0.0, flicker_lines, coplanar_per_100=12.0, coplanar_thresholds=coplanar_lines
        )
        self.assertEqual(report_capped["flicker_level"], 1.0)
        self.assertEqual(report_capped["coplanar_level"], 0.0)
        self.assertEqual(report_capped["level"], 0.0)
        self.assertTrue(report_capped["coplanar_applied"])

        # Missing temporal flicker measurement itself yields 0.0
        report_no_flk = pv.combine_flicker_report(
            None, flicker_lines, coplanar_per_100=0.0, coplanar_thresholds=coplanar_lines
        )
        self.assertEqual(report_no_flk["level"], 0.0)
        self.assertIsNone(report_no_flk["flicker_level"])


class TestPlaceholderAndOcrNormalizer(unittest.TestCase):
    def test_two_consecutive_sample_rule_rejects_transient_noise(self):
        # Single-frame transient OCR noise ("N/A", "{0}") separated by clean samples -> rejected!
        ocr_stream = [
            "Score: 100",
            "Score: 100\nN/A",
            "Score: 105",
            "Score: 110\n{0}",
            "Score: 115",
            "Score: 120",
        ]
        lvl, detail = pv.evaluate_placeholder_samples(ocr_streams=[ocr_stream])
        self.assertEqual(lvl, 1.0)
        self.assertEqual(detail["strings"], [])

        # Persistent placeholder across 2 consecutive samples -> caught!
        persistent_stream = [
            "Score: 100",
            "Score: 100\nN/A",
            "Score: 105\nN/A",
            "Score: 110",
        ]
        lvl2, detail2 = pv.evaluate_placeholder_samples(ocr_streams=[persistent_stream])
        self.assertLess(lvl2, 1.0)
        self.assertEqual(detail2["strings"], ["N/A"])

        # Empty record between two identical non-strict placeholders breaks adjacency
        gapped_stream = ["Score: 100", "N/A", "", "N/A", "Score: 110"]
        lvl3, detail3 = pv.evaluate_placeholder_samples(ocr_streams=[gapped_stream])
        self.assertEqual(lvl3, 1.0)
        self.assertEqual(detail3["strings"], [])

    def test_ocr_o_zero_unit_normalization(self):
        self.assertEqual(pv.normalize_ocr_line("O%"), "0%")
        self.assertEqual(pv.normalize_ocr_line("O %"), "0 %")
        self.assertEqual(pv.normalize_ocr_line("O cm"), "0 cm")
        self.assertEqual(pv.normalize_ocr_line("o m/s"), "0 m/s")
        self.assertEqual(pv.normalize_ocr_line("O m3"), "0 m3")
        self.assertEqual(pv.normalize_ocr_line("O m³"), "0 m³")
        self.assertEqual(pv.normalize_ocr_line("O m^3"), "0 m^3")
        self.assertEqual(pv.normalize_ocr_line("Speed: O   m/s"), "Speed: 0 m/s")
        # Words must never be mutated
        self.assertEqual(pv.normalize_ocr_line("TODO"), "TODO")
        self.assertEqual(pv.normalize_ocr_line("GO %"), "GO %")

        # OCR lines with O/0 unit misreads must not trigger false placeholder hits
        clean_ocr = "Fuel: O%\nDepth: O cm\nSpeed: o m/s\nFlow: O m3\nVolume: O m³"
        self.assertEqual(pv.find_placeholders(clean_ocr, source="ocr"), set())

        # Genuine missing number before volume unit IS still caught
        bad_ocr = "Flow: m3\nVolume: m³"
        self.assertEqual(pv.find_placeholders(bad_ocr, source="ocr"), {"Flow: m3", "Volume: m³"})

    def test_strict_placeholder_ban_at_any_share_even_single_sample(self):
        for token in ("TODO", "TBD", "FIXME", "NULL", "NaN", "todo", "nan"):
            # 1 single sample out of 250 (0.4% < min_share=1%, non-consecutive!)
            stream = ["Score: 100"] * 124 + [f"HUD: {token}"] + ["Score: 100"] * 125
            lvl, detail = pv.evaluate_placeholder_samples(ocr_streams=[stream], min_share=0.01)
            self.assertLess(lvl, 1.0, f"Strict token {token!r} must never pass")
            self.assertIn(f"HUD: {token}", detail["strings"])
            self.assertIn(f"HUD: {token}", detail["strict_strings"])
            self.assertEqual(detail["passing"], [])

        # Even a 1-sample stream catches a strict placeholder rather than hiding behind adjacency
        lvl_one, detail_one = pv.evaluate_placeholder_samples(widget_streams=[["HP: NaN"]])
        self.assertLess(lvl_one, 1.0)
        self.assertEqual(detail_one["strict_strings"], ["HP: NaN"])

        # A 1-sample clean stream cannot earn 1.0 (no adjacent evidence)
        lvl_clean_one, detail_clean_one = pv.evaluate_placeholder_samples(widget_streams=[["HP: 100"]])
        self.assertIsNone(lvl_clean_one)
        self.assertEqual(detail_clean_one["why"], "no adjacent text evidence")

        # Contrast: non-strict placeholder below min_share=0.01 IS excused into passing
        low_share_stream = ["Score: 100"] * 100 + ["N/A", "N/A"] + ["Score: 100"] * 100
        lvl_pass, detail_pass = pv.evaluate_placeholder_samples(widget_streams=[low_share_stream], min_share=0.01)
        self.assertEqual(lvl_pass, 1.0)
        self.assertEqual(detail_pass["strings"], [])
        self.assertEqual(detail_pass["passing"], ["N/A"])

    def test_separate_ocr_vs_widget_regexes_for_hud_bars(self):
        hud_with_bars = "Score: 500\n---\n--\n-\n===\n|||\n___"

        # OCR ignores drawn bars/dividers completely
        self.assertEqual(pv.find_placeholders(hud_with_bars, source="ocr"), set())
        lvl_ocr, detail_ocr = pv.evaluate_placeholder_samples(ocr_streams=[[hud_with_bars, hud_with_bars, hud_with_bars]])
        self.assertEqual(lvl_ocr, 1.0)
        self.assertEqual(detail_ocr["strings"], [])

        # Widget-tree text DOES catch persistent placeholder dashes ("---", "--", "-")
        widget_hits = pv.find_placeholders(hud_with_bars, source="widget")
        self.assertEqual(widget_hits, {"---", "--", "-"})
        lvl_w, detail_w = pv.evaluate_placeholder_samples(widget_streams=[[hud_with_bars, hud_with_bars]])
        self.assertLess(lvl_w, 1.0)
        self.assertIn("---", detail_w["strings"])

        # Bare trailing units are ignored in OCR but caught in widget-tree text
        self.assertEqual(pv.find_placeholders("Speed m/s\n%", source="ocr"), set())
        self.assertEqual(pv.find_placeholders("Speed m/s\n%", source="widget"), {"Speed m/s", "%"})

    def test_evaluate_placeholder_dirs_filters_offscreen_and_damaged_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            rows = [
                json.dumps(
                    {
                        "t": 0.0,
                        "texts": [
                            {"text": "Score: 10", "rect": [10, 10, 100, 20]},
                            {"text": "TODO offscreen", "rect": [1400, 10, 100, 20]},
                            {"text": "NULL zero-width", "rect": [10, 10, 0, 20]},
                        ],
                    }
                ),
                json.dumps(
                    {
                        "t": 2.0,
                        "texts": [{"text": "Score: 20", "rect": [10, 10, 100, 20]}],
                    }
                ),
                "{damaged json line",
                json.dumps(
                    {
                        "t": 6.0,
                        "texts": [{"text": "N/A", "rect": [10, 10, 100, 20]}],
                    }
                ),
            ]
            (run_dir / "texts.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (run_dir / "frame_00.png").write_bytes(b"")
            (run_dir / "frame_01.png").write_bytes(b"")

            ocr_map = {
                run_dir / "frame_00.png": "Fuel: O%\n---\n|||",
                run_dir / "frame_01.png": "Fuel: O%\n===",
            }
            lvl, detail = pv.evaluate_placeholder_dirs([run_dir], ocr_fn=ocr_map.__getitem__)
            self.assertEqual(lvl, 1.0)
            self.assertEqual(detail["strings"], [])
            self.assertEqual(detail["channels"], {"widget": 3, "ocr": 2})


if __name__ == "__main__":
    unittest.main()
