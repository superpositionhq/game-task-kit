# Local verification jobs

Run these tools from the extracted task-from-game release. No cloud, sign-in, admin access or desktop input
is needed. Use only trusted projects and plans. The worker is a development tool and runs native code with
your permissions. Never point it at instructions or a plan supplied by a solver. Keep cache, plan and job
directories outside the checkout, public inputs, package and model workspaces. Use short paths on a local
disk. For each private directory outside the task tree, include it in the local run audit.

## Queue independent batches by default

Use one short private queue per campaign and one fixed kit copy. Plan all known follow-through steps
including extraction and audits before launching. Keep dependent steps in one plan using @ references.
Freeze external inputs, binaries and toolchain. The queue fingerprints declared inputs, project source
and worker modules before submission and checks them at pickup. Keep the originals unchanged throughout.

```powershell
$py = '.\template\tests\python\python.exe'
$q = 'C:\tasks\private\q1'
& $py batch_queue.py enqueue $q --plan C:\tasks\private\pilot.json
& $py batch_queue.py enqueue $q --plan C:\tasks\private\controls.json
& $py batch_queue.py status $q
& $py batch_queue.py wait $q
```

The hidden worker drains requests in submission order, one at a time, even after a failed or review
result. Each job folder holds plan.json, worker.log, progress.json, step receipts and finally done.json.
Duplicate fingerprints are rejected. Use a fresh queue for intentional repeats. Use pause between jobs
and resume after a pause or verified interruption. Check for orphan processes first. Resume skips sealed
receipts and recovers interrupted steps. Retry a sealed failure in a new queue after fixing its cause.
Never run jobs.py directly on a queue entry.

While it runs, advance other authorized work. Then wait in the active turn. If a shell returns a session
handle keep polling that handle. Exit 0 means finished, 2 failure or empty, 3 review, 4 paused or inactive,
5 optional --timeout seconds elapsed. Inspect every receipt even on mixed results. Resolve faults, review
weak boundaries and submit follow-ups immediately where possible. Respect explicit pauses and permission
gates. A worker can complete queued work after the turn ends. It cannot wake a chat, invent new probes,
approve a gate, use the desktop for you or launch cloud runs.

## Single job diagnostics

From the kit root, choose a new job directory. Paths in the plan are relative to the plan file.
Use the bundled interpreter. A source-only checkout lacks the packaging and video tools.

```powershell
$py = '.\template\tests\python\python.exe'
& $py jobs.py start C:\tasks\private\job01 --plan C:\tasks\private\pilot.json
& $py jobs.py status C:\tasks\private\job01
```

The launcher returns the PID and directory. The independent child writes worker.log, progress.json and
one receipt named STEP.done.json per completed step. Follow the receipt's folder to result.json. A waiting
worker is already queued. Do independent work and check progress between batches. Do not launch a duplicate.
The worker survives its launcher exiting. Signing out, rebooting, sleep or a host killing a process tree can
still interrupt it. Check for orphaned tools before resuming an interrupted worker.

Use `jobs.py resume C:\tasks\private\job01` with the same plan and unchanged inputs. Each retry uses a fresh
directory. Completed steps are retained. Check status for failed steps and worker.log for the cause. Later,
independent steps run even if a step fails. When the evidence, source, implementation or plan changes, create
a new job. The cache can still avoid compilation. Use `run` instead of `start` for a foreground CLI that exits
0 on success, 2 on failure or 3 for a completed audit requiring review. Neither mode sends desktop input.

### Example plan

Use a private author copy named UEGame.uproject inside the project directory. Replace the example toolchain
label with the installed compiler and SDK versions and any dependencies outside the project. Update that label
when those inputs or a custom engine change. Supply an engine installation root as `engine` if detection fails.

```json
{
  "steps": [
    {"name":"dev","kind":"build","project":"source","cache":"cache","toolchain":"MSVC-14.44 SDK-26100 stock","instrument":true},
    {"name":"logic","kind":"headless","build":"dev","inputs":"controls.txt","seconds":6,"fps":60,"seed":714},
    {"name":"shots","kind":"shots","build":"dev","inputs":"controls.txt","seconds":6,"fps":60,"seed":714,
     "events":{"began":{"field":"phase","value":"playing"},"hurt":{"field":"actors.0.hp","op":"lt","value":90}}},
    {"name":"path","kind":"measure","status":"@logic/play/status.jsonl",
     "queries":{"movement":{"kind":"motion","axes":["actors.0.x","actors.0.y","actors.0.z"],"window":[1,4],"max_gap":0.2},
                "damage":{"path":"actors.0.hp","agg":"delta","since":{"field":"phase","value":"playing"},"window":[0,4]}}}
  ]
}
```

Adapt status fields, seed, inputs and camera to the public contract. Use the actual playback tick rate. The
replay uses `-InputFile`, `-StatusFile`, `-Duration` and `-Seed`. Optional gameplay flags use
`"options":["Play","Camera=side"]`. Missing observations are errors. Short probes are limited to 60 simulation
seconds. Use a complete formal play for longer sequences.

## Share the machine and builds

- All cooperating v0.7 workers and grader processes share Windows mutexes. With at least 24 GiB RAM and
  eight logical processors, two CPU replays or one CPU replay and one renderer can coexist. Otherwise one job
  runs. A build or recorded desktop play reserves the machine's kit slots. On low available RAM or less than
  1536 MiB free VRAM (queried via DXGI on AMD, Intel, or NVIDIA DirectX 12 hardware, with `nvidia-smi` strictly
  optional when an NVIDIA adapter is present), relevant jobs wait with a timeout. Without a VRAM reading the
  one-renderer limit still applies. Other applications and older kits are outside this scheduler. The official
  grade time limit still applies, including waits. Never run two jobs against the same formal workspace.
- Formal Windows grading runs enforce restricted-token + Low-IL + kill-on-close Job Object isolation (`winbox.py`)
  for candidate build and game processes, which requires an elevated verifier session. For non-elevated local
  development runs, set `WINBOX_DISABLE=1` in the environment or pass `--no-winbox` to `grade.py`.
- The build cache is shared only by jobs given the same private cache directory. It fingerprints source,
  configuration, assets, engine markers, packaging code, toolchain label and instrumentation. It skips
  top-level generated folders. Put all required source files in the source tree and use self-contained
  projects. Directory links are rejected. A cache hit verifies the whole archive before copying it into a
  new job. Scratch projects and installed plugins never change the approved source. A damaged entry moves
  aside. Keep space for the source, build, archive and private working copy. No automatic eviction: check
  free disk space before launching jobs (hold heavy builds/captures below 30 GiB free; hold all new work
  below 15 GiB free) and remove superseded scratch runs, raw PNG dumps and old cache entries once newer
  verified evidence replaces them.
- Start timing, route or camera adjustments with a short isolated probe (15–30 seconds) before queueing a
  full-length play or matched multi-arm capture, and never run timed desktop captures alongside heavy CPU
  or disk replays on the same machine.
- `instrument:true` installs KitFrames only in the disposable project copy. Use a Development C++ project
  with a game target capable of building a project plugin. Keep the normal build separate. Validate the
  capture plugin on one short pilot before relying on it. If it cannot build or capture the intended HUD,
  use the uninstrumented clip route. Never substitute diagnostic builds for the scored export.

## Collect evidence once

- `shots` reads a flushed UTF-8 status stream, one JSON object per line with increasing simulation seconds
  in `time`. It asks Unreal for a frame only at a matching event. Up to 64 named events share one replay.
  Conditions use a dot path with zero-based array indices, `op` of eq, ne, gt, ge, lt or le, and a scalar
  `value`. Optional `after` and `until` bound the sample time. Set `edge:true` for the transition into a
  match. The first true sample counts as an edge. Same-tick events share a PNG. events.json maps names to
  observed times and images. Missing events, missing PNGs, failed decoding and uniform frames need review.
  These are sampling times. The image comes from a subsequent draw and may omit Slate. Use frequent status
  samples and a continuous clip for transient action. Verify visible consequences independently.
- `render` uses the same arguments as `headless` and saves play/probe.mp4 and play/status.jsonl. Both accept
  an existing `exe` under Binaries/Win64 instead of a build step. Use `extract` to collect events without
  replaying a retained fixed-step clip. Give it `video`, `status`, `events`, `fps` and `offset` (the integer
  frame index corresponding to simulation time zero). Confirm alignment on a known visible event. It
  decodes the chosen 1200 by 675 image area, dropping the encoding pad row. Do not assume desktop video is
  aligned. Never submit raw private recordings with unrelated applications.

## Reuse measurements

Import `probes` in checks.py. Use `measure` with `first`, `last`, `min`, `max`, `mean`, `median`, `span`,
`changes`, `count` or `delta`. In a measure step, each query can instead set `kind` to `event` with a
`condition`, `motion` with coordinate `axes`, or `contact` with two sets of axes `a`, `b` and the two
`radius_a`, `radius_b` values. Numeric queries can restrict the time window, set a minimum sample count
and reject excessive sample gaps. A missing field, time gap or empty selection never earns points.
Use `region` on independent RGB24 frames for visible changes and `agreement` on time/value pairs to
check separate signals with a known lag. Self-reported state alone never earns points.

Use consistent units. The last motion axis is vertical by default. Measure vertical acceleration only
during free flight. Three-sample deviation includes deliberate turns. Test jitter on a steady segment.
Contact uses swept sphere proxies between samples. A crossing flags possible tunnelling, not a proven mesh
intersection. Do not infer arm or cloth clipping from actor centres. Require appropriate observed geometry
and independent visual evidence. Do not require private bone names or a particular implementation.

## Audit a boundary

Use an `audit` step with a name and a `checks` object. Each entry includes at least two independent plays on
each side, the predeclared threshold, the passing direction (ge or le), and optional measurement resolution.
The positive side is a known correct control. The negative side is a deliberately broken control. Values may
be literals from dated evidence or references like `"@path/movement.peak_speed"`. Keep the sources with the plan.

```json
{"name":"limits","kind":"audit","checks":{
  "speed":{"positive":[5.1,5.12],"negative":[2.8,2.9],"threshold":4,"direction":"ge","resolution":0.05}
}}
```

The audit flags wrong-side observations. It flags a fragile boundary when the nearest margin is no larger
than the larger observed within-side range or the resolution. This is a conservative warning, not a
statistical guarantee. Inspect the evidence, repeat with fresh seeds where appropriate and repair or
replace an unreliable measurement. Keep gaps in required coverage open until resolved. Never fit
a boundary to a model score. Nothing in the audit changes
a grade. Keep the audit and control data private.
