# Unreal Trace Audio Parsing, Package Audit, and T3 Integrity Helpers

This note documents three standalone, zero-dependency utilities added for verifying audio playback, auditing task packages before submission, and protecting locked starter/measuring files in T3 maintenance tasks.

---

## 1. Pure-Python `.utrace` Audio Parser (`utrace_parser.py` & `probes.audio_events()`)

`template/tests/grader/utrace_parser.py` parses Unreal Trace `2CRT` v4.7 `.utrace` files directly in Python (compatible with Unreal Engine 5.8.2, 5.8.4, and source builds without matching a native plugin DLL or `BuildId`). It uses `lz4.block` or system `liblz4` when available and automatically falls back to a built-in pure-Python LZ4 block decompressor.

### CLI Usage

```sh
python3 tests/grader/utrace_parser.py path/to/run.utrace > audio.jsonl
```

- **stdout**: one compact JSON object per `Audio.SoundStart` event with 7 fields:
  ```json
  {"event":"sound_start","asset":"/Game/Audio/SFX_Jump","sound_class":"SFX","game_tick":42,"trace_s":1.35,"device":1,"play_order":7}
  ```
- **stderr**: summary line `<N> game frames, <M> sound starts`.

### Python Usage via `probes.audio_events()`

`template/tests/grader/probes.py` exposes `audio_events(source, *, asset=None, sound_class=None, after=None, until=None, device=None)`, which accepts a `.utrace` path, a `.jsonl`/`.json` path, raw `.utrace` bytes, or already-parsed rows:

```python
import probes

# Parse directly from a .utrace capture and filter by asset and time window
jumps = probes.audio_events("captures/run.utrace", asset="SFX_Jump", after=1.0, until=5.0)
music = probes.audio_events("captures/run.utrace", sound_class="Music", device=1)
```

---

## 2. Pre-Submission Package Audit CLI (`audit_package.py`)

`task-from-game/audit_package.py` performs static and packaging checks on a task package directory without importing or executing any code inside it.

### CLI Usage

```sh
python3 task-from-game/audit_package.py path/to/package
python3 task-from-game/audit_package.py path/to/package --json
python3 task-from-game/audit_package.py path/to/package --skip-video
```

- Exit code `0`: no errors (`verdict: "PASS"`).
- Exit code `1`: one or more error findings (`verdict: "FAIL"`).
- Exit code `2`: invalid path or CLI arguments.

### Checks Performed

1. **Grader AST & Source Anti-Patterns (`grader_ast`)**:
   - Stage-level `max(0, earned - penalty)` clamping (`stage_floor`) and double zero-clamping (`double_floor`).
   - `@gated` zeroing decorators (`gated_decorator`) and `binary_reward = True`.
   - Global multiplicative rescaling (`score *= ...`, `reward = reward * ...`, `play_share`, `built_full`).
   - Host home directory access via `expanduser('~')` or `Path.home()` outside read-only Unix fallback branches.
   - Hardcoded GPU model strings (e.g. `NVIDIA L4`, `RTX 4090`) and personal home paths (`/Users/...`, `C:\Users\...`, `/home/...`).
2. **Windows Launcher Contract (`launcher`)**:
   - Verifies `tests/test.bat` invokes Python with `-I` (isolated mode).
   - Verifies stale `reward.json`, `score.json`, and `status.json` files are deleted both before Python runs and on non-zero failure exit, with no premature zero-reward write.
3. **Rubric Tier Reachability (`rubric`)**:
   - Verifies every active tier in 5-tier gradient items (`0`, `0.25`, `0.5`, `0.75`, `1`) is reachable by `floor(4 * m / N) / 4` for `N`-subcheck items unless explicitly marked unused/unreachable.
   - Flags tier collisions (`m/n` claims that disagree with quantization) and conflicting subcheck counts across `rubric.json` and check maps.
4. **Public-Contract Text & Binary Leak Scanner (`public_leak`)**:
   - Scans `instruction.md`, `GDD.md`, `docs/`, and text inputs for rubric IDs (`R01`–`R99`), point/weight leaks, grading tier/cap rules, and personal paths.
   - Inspects PNG `tEXt`/`iTXt`/`zTXt` metadata chunks and ASCII/binary FBX files under `environment/inputs/` for build-path or personal-path leaks.
5. **Single-Version Evidence & Packaging Reconciliation (`packaging`)**:
   - Validates `task.toml` metadata, semver `task_version`, timeouts, and `starter_project` path.
   - Verifies `SHA256SUMS` (if present) with path-traversal protection.
   - Reconciles `reward.json`, `score.json`, `summary.json`, and `status.json` against each other and `task.toml`.
   - Rejects duplicate/competing answer versions and retired/archived result folders.
   - When gameplay videos exist under `evidence/`, verifies `duration >= 60s` and `resolution <= 1200x675` via `ffprobe` (emitting an informational notice if `ffprobe` is not installed).

---

## 3. T3 Protected-File Digest Helper (`integrity.py`)

`template/tests/grader/integrity.py` generates and verifies SHA-256 manifests for T3 maintenance tasks:

- **`start_digest.json`** (`build_start_digest`): CRLF-normalized SHA-256 digests across starter text directories (`Source`, `Config`, `Content/Data`) so Windows/macOS line-ending differences do not cause false positives while binary assets retain exact byte hashes.
- **`measuring_digest.json`** (`build_measuring_digest`): exact binary SHA-256 digests for protected maps/test harnesses plus optional canonical hashes for locked CSV columns (`locked_tables`) and locked key-value CSV entries (`locked_kv`).

### Python Usage

```python
import integrity

# Generate digests at packaging time
start = integrity.build_start_digest(project_root, normalize_text=True)
measuring = integrity.build_measuring_digest(
    project_root,
    files=["Content/Maps/TestArena.umap"],
    locked_tables={"Content/Data/units.csv": {"columns": ["id", "speed"], "unique_key_column": "id"}},
    locked_kv={"Content/Data/rules.csv": ["tick_rate", "gravity"]},
)
integrity.write_digest_file(grader_dir / "start_digest.json", start)
integrity.write_digest_file(grader_dir / "measuring_digest.json", measuring)

# Verify during grading
result = integrity.verify_digests(submitted_project, integrity.load_digest_file(grader_dir / "measuring_digest.json"))
assert result["ok"], f"Protected files altered: {result['changed']}"
```

### CLI Usage

```sh
python3 tests/grader/integrity.py generate --project path/to/project --out measuring_digest.json --files Content/Maps/TestArena.umap
python3 tests/grader/integrity.py verify --project path/to/submission --digest measuring_digest.json --json
```
