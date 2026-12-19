# Reusable Visual and Geometry Quality Probes

`template/tests/grader/probes_visual.py` provides deterministic, engine-agnostic building blocks for measuring 3D render clipping, coplanar z-fighting, temporal flicker, and placeholder UI text.

All optional numerical and imaging packages (`numpy`, `scipy`, `trimesh`, `cv2`, `PIL`) are imported lazily. The module imports cleanly and falls back to pure-Python implementations when optional packages are absent, while accelerating automatically when they are installed.

## 1. Fast Exact 3D Mesh Clipping

Use `sweep_aabb_overlaps`, `pair_clip_depth`, and `evaluate_scene_clipping` to measure surface interpenetration across scene geometry dumps.

### Key mechanisms
- **X-axis sweep-and-prune (`sweep_aabb_overlaps`)**: Sorts world bounding boxes by `min[0]` and binary-searches disjoint X ranges instead of running an $O(N^2)$ pair scan, returning canonical lexicographically ordered `(i, j)` index pairs.
- **Exact AABB point pre-filter (`filter_points_in_aabb`, `surface_pair_depth`)**: Before calling `trimesh.proximity.signed_distance(B, pts)`, discards sampled surface points of `A` lying outside `B`'s world AABB. Any point outside `B`'s AABB strictly has negative signed distance, so the filter is mathematically exact while avoiding redundant proximity queries.
- **Non-watertight convex-hull / separating-axis fallback (`hull_pair_depth`, `separated_by_axis`)**: Open shells such as foliage cards, trees, or single-sided static meshes make signed-distance inside tests unreliable. When a target mesh is non-watertight (or `trimesh` is unavailable), `surface_pair_depth` falls back to convex-hull / separating-axis penetration depth and surface-area share.
- **Fair scene-instance gating (`evaluate_scene_clipping`)**: Gates only on actual classified scene instance counts (`min_instances`) and populated scene coverage (`min_scenes`), **never** on overlapping AABB pair count. Clean scenes with zero or fewer than 50 overlapping pairs pass gating and score `0.0` clipping pairs per 100 instances.

### Example
```python
from probes_visual import evaluate_scene_clipping, load_mesh_instances

scene_a = load_mesh_instances("captures/map_a/meshes.jsonl", classify=classify_mesh)
scene_b = load_mesh_instances("captures/map_b/meshes.jsonl", classify=classify_mesh)

clip_per_100, coplanar_per_100, facts = evaluate_scene_clipping(
    [scene_a, scene_b],
    min_instances=100,
    min_scenes=2,
    depth_threshold=0.05,
    share_threshold=0.05,
    resting_depth=0.02,
)
```

## 2. Coplanar Z-Fighting and Decoupled Temporal Flicker

Use `plane_keys`, `coplanar_pair`, `temporal_flicker_frames`, `detect_sequence_flicker`, and `combine_flicker_report` to measure static-camera z-fighting and flicker without conflating missing geometry with rendering failures.

### Key mechanisms
- **Coplanar triangle detection (`plane_keys`, `coplanar_pair`)**: Quantizes non-degenerate triangle normals (~1 degree), plane offsets (`tol=0.001` m), and centroid positions (`spatial_bin=0.05` m) to flag pairs sharing at least `min_triangles` (default 3) overlapping coplanar triangles prone to z-fighting.
- **Connected-component sign-flip detection (`temporal_flicker_frames`, `detect_sequence_flicker`)**: Evaluates consecutive-frame luminance differences on a 0–255 scale, counts per-pixel sign flips exceeding `diff_threshold` (default `8.0`), and flags a camera when an 8-connected cluster of at least `min_cluster_pixels` (default `50`) pixels flips sign at least `min_sign_flips` (default `6`) times. Missing expected camera captures count as flickering so incomplete output never keeps credit.
- **Decoupled reporting (`combine_flicker_report`)**: Applies an optional coplanar cap only when `coplanar_per_100` is actually measured. Missing coplanar geometry (`coplanar_per_100=None`) **never** zeros out or suppresses a valid temporal flicker measurement.

### Example
```python
from probes_visual import combine_flicker_report, temporal_flicker_frames

camera_share, details = temporal_flicker_frames(
    ["captures/map_a/qa", "captures/map_b/qa"],
    expect_per_dir=6,
)

report = combine_flicker_report(
    camera_share,
    flicker_thresholds={"one": 0.0, "half": 0.25, "zero": 0.5},
    coplanar_per_100=coplanar_per_100,  # None is safely ignored without zeroing flicker
    coplanar_thresholds={"one": 1.0, "half": 5.0, "zero": 10.0},
    details=details,
)
```

## 3. Adjacent-Sample UI Placeholder Detection and OCR Normalizer

Use `normalize_ocr_line`, `find_placeholders`, `evaluate_placeholder_samples`, and `evaluate_placeholder_dirs` to detect unpopulated HUD text while filtering transient OCR artifacts.

### Key mechanisms
- **Two-consecutive-sample persistence rule**: Regular placeholder matches (such as `N/A`, `{0}`, `%s`, `LOC_*`, or `0/0`) must appear in two consecutive valid samples of the same stream to count. Single-frame transient OCR glitches are rejected, and empty or malformed records break adjacency.
- **Conservative `O`/`0` unit normalization (`normalize_ocr_line`)**: Rewrites standalone `O`/`o` immediately before measurement units (`%`, `cm`, `m/s`, `m3`, `m³`, `m^3`) into `0` on OCR lines only, preventing false positives on zero readouts without altering regular words or widget-tree text.
- **Strict ban on severe placeholder tokens (`STRICT_PLACEHOLDER_PATTERN`)**: `TODO`, `TBD`, `FIXME`, `NULL`, and `NaN` (case-insensitive) are flagged at **any** frame share—even on a single sample—and are never excused by `min_share`.
- **Separate OCR vs widget-tree regexes (`OCR_PLACEHOLDER_PATTERNS` vs `WIDGET_PLACEHOLDER_PATTERNS`)**: OCR text ignores symbol-only lines and dash/bare-unit patterns so drawn HUD bars, borders, and dividers (`---`, `===`, `|||`) are not misread as placeholder dashes, whereas widget-tree dumps still flag literal `"---"` placeholder strings.

### Example
```python
from probes_visual import evaluate_placeholder_dirs, evaluate_placeholder_samples

# From directories with texts.jsonl and frame_*.png
level, detail = evaluate_placeholder_dirs(["captures/play_1/qa", "captures/play_2/qa"])

# Or directly from in-memory widget and OCR text streams
level, detail = evaluate_placeholder_samples(
    widget_streams=[["Score: 100", "Score: 120", "Score: 140"]],
    ocr_streams=[["Fuel: O%\n---", "Fuel: O%\n===", "Fuel: 5%\n|||"]],
    min_share=0.01,
)
```

## Fairness Invariants Summary

1. **Never gate clipping on overlap counts**: Always gate on scene instance counts and scene coverage so clean builds with zero overlaps earn full credit.
2. **Never zero flicker when coplanar data is missing**: Keep temporal flicker scoring decoupled from optional geometry-dump coplanar caps.
3. **Never excuse severe placeholders**: Reject transient OCR noise with the two-consecutive-sample rule, but fail `TODO`/`TBD`/`FIXME`/`NULL`/`NaN` at any frame share.
4. **Never penalize drawn HUD dividers in OCR**: Keep OCR and widget-tree placeholder pattern sets distinct and normalize `O`/`0` before units on OCR text only.
