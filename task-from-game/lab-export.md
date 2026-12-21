# Lab Harbor 1.4 export

Run the buyer audit on the authored 1.3 directory as usual. Use a current kit launcher and grader, including the release Python runtime. With Python 3.11 or newer, run this from the kit directory.

```powershell
python export_lab_package.py package task-lab.zip
```

The ZIP uses a flat task root. Instructions and the rubric are copied unchanged. Buyer metadata is retained in evidence/buyer_metadata.json. Keep private runs and unrelated files outside the task tree. Review the exported contents before submission.

* For limits over eight hours, including the template's twelve hours, append `--research APPROVED_ID REVISION`. The exporter preserves both limits. Lab checks the approval and project caps.
* For an already prepared and verified starter bundle, append `--bundle SHA256 /workspace/inputs/assets/starter`. The corresponding subtree is omitted from the ZIP. Verify the bundle contents, mount and engine patch independently.
* Supply a verified kit reference directory with `--reference DIRECTORY` or use evidence/records/reference inside the package. Provide the original score.json with item levels, reward.json, status.json, versioned machine.txt and exit.txt. The exporter checks consistency and derives penalty occurrence and satisfaction from the measured levels. Keep the originals privately. Without records the ZIP is useful for diagnostics and will lack required evidence. Export cannot prove provenance.

The exported launcher enables `HARBOR_STAGE_C_BROKER=1`. The buyer launcher also accepts this flag or `HARBOR_JUDGE_REQUESTS_PATH` pointing to judge_requests.json in VERIFIER_LOGS. With neither set, normal SOL_RUNNER_CONFIG behavior continues. Pending status and a manifest mean that Stage C must still settle the score. Use a broker supporting sol_median and signed deterministic_weights. Check Lab format, UE5 QC and actual Windows execution separately.

## Offline checks

Run `python -m unittest discover -s tests` at the repository root. With Lab's formats and verifier-qc importable, set LAB_OFFLINE_CHECKS=1 for additional ZIP validation. With the updated Lab backend on PYTHONPATH, set LAB_BROKER_CHECKS=1 to validate the emitted manifest and replay fixed ballots through the reducer. These tests make no judge calls.
