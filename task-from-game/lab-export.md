# Lab Harbor 1.4 export

## Baked game runners

Lab selects the verified runner. Projects and tasks cannot choose an image. This kit's buyer
launcher and grader target the first row only. The [runner matrix](runner_matrix.json) also
lists the other Harbor game runners. A family such as `5.8.x` does not guarantee an arbitrary
patch. Ask the Lab team to bake and verify a new version before authoring for it.

| Engine | OS | Target | One GPU | CPUs | RAM (MiB) | Storage (MiB) |
|---|---|---|---|---:|---:|---:|
| UE 5.8.4 | Windows | PC | L4, T4 | 16 | 57,344 | 307,200 |
| UE 5.8.x | Linux | PC | L4, T4, A100 | 8 | 32,768 | 204,800 |
| Unity 6000.3.x | Linux | PC, Android | L4, T4, A100 | 8 | 32,768 | 204,800 |
| Godot 4.7.x | Linux | PC, Android | L4, T4, A100 | 8 | 32,768 | 204,800 |
| UE 5.8.4 | Linux | Android **pending, unavailable** | — | — | — | — |

Set `gpus = 1` and optionally `gpu_types = ["l4", "t4"]` in `[environment]`. Place task
files and small offline dependencies in `environment/inputs/`. Keep the engine, OS and
toolchain unchanged. Do not request a custom `docker_image`, declare `[[environment.mcp_servers]]`, add setup scripts or depend
on downloads. The historical scratch placeholder has no effect. The audit checks declarations
and file layout. Verify actual tool availability on the baked runner before delivery.

## Export

**P0 (BLOCK)** if fewer than two items weigh +10 or the rubric or grader breaks the scale.
Gradients describe all five `levels` and award only 0, 0.25, 0.5, 0.75 or 1. Binary items omit `levels` and award only 0 or 1.

Run the buyer audit on the authored directory as usual. Use a current kit launcher and grader, including the release Python runtime. With Python 3.11 or newer, run this from the kit directory.

```powershell
python export_lab_package.py package task-lab.zip
```

All ZIP entries sit inside one folder named for the validated task ID. Lab strips this folder at intake. Instructions and the rubric are copied unchanged. Buyer metadata is retained in `evidence/buyer_metadata.json`. Keep private runs and unrelated files outside the task tree. Review the exported contents, then upload the ZIP directly in the SP Lab UI.

* The ZIP and its expanded files must each fit within 10 GiB. The expert estimate may be up to 12,000 minutes (200 hours).
* Windows UE5 allows 16 CPUs, 307,200 MiB storage and 57,344 MiB task memory. Audit and ordinary export reject all higher requests.
* For limits over eight hours, including the template's twelve hours, append `--research APPROVED_ID REVISION`. The exporter preserves both limits. Lab checks the approval and project caps.
* For an already prepared and verified starter bundle, append `--bundle SHA256 /workspace/inputs/assets/starter`. The corresponding subtree is omitted from the ZIP. Verify the bundle contents, mount and engine patch independently.
* Supply a verified kit reference directory with `--reference DIRECTORY` or use `evidence/records/reference` inside the package. Provide the original `score.json` with `task_id`, `task_version`, `status`, `exit_code`, `elapsed_s`, score mark, descriptions, weights and measured levels, `reward.json`, `status.json`, versioned `machine.txt` and `exit.txt`. The grader records the identity and explicit completion fields (`status: "scored"`, `exit_code: 0`, `elapsed_s`) when `task.toml` is present above `tests/`. Leave unbound records out of the export and retain them privately. Never fill in missing receipt fields after a run. The exporter checks the mark against the authored scoring inputs and derives penalty occurrence and satisfaction from the measured levels. Keep the originals privately. Without records the ZIP is useful for diagnostics and will lack required evidence. Export cannot prove provenance.

## Up-front local checks vs. Lab checks

Run local format, privacy, asset, rubric, buyer audit and export checks before uploading. On first upload, include clean
local starter (`--baseline`) and reference receipts. After upload, SP Lab runs static and automated AI verifier review
(distinguishing blocking P0 contract/integrity defects from P1 review findings and P2 warnings) and then executes cold
builds, starter/reference gates and model runs on the baked Windows UE 5.8.4 cloud runner.

When addressing Lab review feedback on a same-major revision where the game itself did not change, iterate locally using
saved plays (`grade.py --rescore <folder> --only <IDs>`, then full `--rescore`, or `--update` for a single changed play
after a 15–30 s short probe) instead of re-recording the full suite from scratch. Where a project supports pinning an
immutable reference receipt from a prior verified upload, preserve the original bytes untouched—never edit or relabel
historical receipts.

The exporter accepts only nine pinned nested archives from the NumPy, pkg_resources and trimesh runtime resources. Both their relative paths and compressed bytes must match. This includes no general Python ZIP exemption.

## Deferred Sol compatibility

For a nonempty `tests/grader/sol_items.json`, verify the target runs Lab commit `7d7de6e6710ae2e53964d19a20449f8de913d26b` and run the broker integration checks below before export. Append `--sol-median-release 7d7de6e6710ae2e53964d19a20449f8de913d26b` to confirm that target. The offline exporter rejects omitted or unknown releases for Sol tasks. It cannot inspect a deployment. The broker must accept the calibrated ballot with a boolean sufficient field, a numeric or null level, and a reason. Older brokers may request a string option instead. There is no weighted_mean fallback.

For Sol tasks without `--preserve-grader`, the exported launcher enables `HARBOR_STAGE_C_BROKER=1`. The buyer launcher also accepts this flag or `HARBOR_JUDGE_REQUESTS_PATH` pointing to `judge_requests.json` in `VERIFIER_LOGS`. With neither set, normal `SOL_RUNNER_CONFIG` behavior continues. Pending status and a manifest mean that Stage C must still settle the score. Use a broker supporting `sol_median` and signed `deterministic_weights`. Check Lab format, UE5 QC and actual Windows execution separately.

## Offline checks

Run `python -m unittest discover -s tests` at the repository root. With Lab's formats and verifier-qc importable, set `LAB_OFFLINE_CHECKS=1` for additional ZIP validation. With the pinned Lab backend on `PYTHONPATH`, set `LAB_BROKER_CHECKS=1` to verify the dispatcher prompt and schema and replay both sufficient and insufficient ballots through settlement. The tests use in-memory storage and a simulated provider.

## Appendix: migrating legacy and frozen packages

Only needed when exporting older buyer packages (`1.3`, `1.8`, or `2.0.0` headers) or frozen tasks without modifying their grader:

* **Legacy RAM conversion:** Only frozen exports with `--preserve-grader` interpret exactly `65,536` MiB as legacy host RAM (reserving 8 GiB for Windows and writing `57,344` MiB for both agent and verifier). Other values above `57,344` MiB fail validation.
* **Engine patch override:** Use `python export_lab_package.py package task-lab.zip --ue-version 5.8.4 --preserve-grader` for a verified 5.8.4 project whose buyer metadata only specifies `5.8`. The override applies to the Lab runtime. Project associations must still match. A starter directly under `environment/inputs/assets/starter` or `environment/inputs/project` may have an explicitly empty `EngineAssociation` only with a concrete override, matching buyer major/minor and matching solution project. The descriptor stays unchanged. Missing `sol_items.json` means deterministic grading.
* **Byte preservation:** `--preserve-grader` keeps `instruction.md`, `tests/`, `environment/inputs/` and `solution/` byte-identical. A root `GDD.md` moves to `evidence/` and an overlapping starter bundle is rejected. No grader version or broker activation is injected. Check historical version evidence, runner configuration and project limits separately. The package instruction alone cannot establish what an earlier solver received.
* **Legacy `sol_items.json` score marks:** The current grader treats a missing `tests/grader/sol_items.json` as an empty selection. For reference validation, the score mark omits only that file's digest when absent, following calibration order. An explicit empty list still contributes the hash of its exact bytes. Removing the file invalidates a mark computed with it present. Missing required inputs and unknown historical marks fail validation. The exporter never upgrades a frozen grader, so check that an older grader supports its own file layout.
