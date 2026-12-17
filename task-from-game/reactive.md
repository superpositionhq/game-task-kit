# Reactive plays for timing-sensitive tasks

The kit owns the simulation clock contract, observation exchange, input delivery, ordered decisions,
trace and limits. The contractor's agent writes a private strategy in checks.py for the task once.
Use the same plan across builds and models. No LLM, human choices, network services, random exploration
or elapsed wall time in decisions. An agent may inspect footage and revise the plan during authoring.

## Before locking the public interface

Name the conditions a player must reach. Separate positioning, timing, action and consequence.
If layout or timing can vary, try a different valid layout or tempo. Prefer an existing event wait or
a small fixed set of strategies when they cover those cases. Use the adapter below for new tasks
that need per-step decisions. Do not change a locked brief or require a new interface retroactively.
Keep ordinary menu-to-finish play, independent visual and input checks, and opposite controls.

## Optional Unreal adapter (experimental)

For a new task with permission to supply this integration, disclose the unmodified generic
`author/KitRoute.h` as a technical asset and document the following interface in the GDD.
Put a copy in the reference module and supply the same header alongside the starter assets. Add
Json, Engine, Core, CoreUObject and InputCore to the module dependencies. Keep the T1 starter empty.
Only publish the adapter, input names, numeric observations, units and cadence. Keep policies,
test situations, point values and traces private. If integration is disallowed, use existing controls.

- In a headless fixed-step play with `-KitRoute=<absolute output folder> -KitSteps=N`, hold one
  FKitRoute per play. Start the controller at the same documented playable state every time. Call
  Step once per simulation frame before the local PlayerController processes input, including
  after win or loss. Keep time moving through terminal states. Run the same gameplay code as normal.
  Never combine with an input file, a second bot or a duration that exits before the last step.
- Supply a fresh flat JSON object of finite numbers each step. Define every field and its absent
  value. Reserve frame and age. Choose targets by a documented rule with a stable tie break.
  Measure uses pawn origin to target collision in cm and relative yaw in degrees. Check its return
  value. A custom simulation can expose equivalent observations. Treat both as untrusted.
- Use a fixed list of public gameplay keys. Example inside that pre-input hook, for a straight
  path with one target and no menus, with Route stored on the controller and Row allocated each tick

```cpp
const TSharedRef<FJsonObject> Row = MakeShared<FJsonObject>();
const bool bFound = Pawn && Target && FKitRoute::Measure(*Pawn, *Target, *Row);
Row->SetNumberField(TEXT("present"), bFound ? 1 : 0);
if (!bFound) Row->SetNumberField(TEXT("range_cm"), -1);
const auto Result = Route.Step(*PC, Row, {EKeys::W, EKeys::LeftMouseButton});
```

- Inactive leaves ordinary controls alone. Applied means process one normal step, including
  normal status output. The following call after N steps returns Complete. Flush the usual ended
  row and exit. On Error log the fault and exit without claiming success. Route steps exchange
  files only in their fresh play folder. The wall-clock watchdog only aborts a stuck exchange.
  Verify press, hold and release reach the actual game. Simulated keys cannot prove OS input,
  visual responsiveness or a UI that consumes keys before the player controller.
- The grader starts this play with null rendering. Confirm the same decisions and consequences
  on clean repeated plays before using it. Compare with a rendered play and ordinary controls.
  A play without any exchange is marked `no route` so the empty starter can still be graded.
  Once an exchange begins, an incomplete handshake blocks scoring. Investigate unknown keys,
  missing fields, a missing route on a playable build or divergent traces before sign-off.
  Keep all ordinary plays available. Use `play.ok` before reading any reactive evidence.
  This adapter has no generic audiovisual proof. Do not use it alone to score any feature.

## Author one policy per task in checks.py

Add a headless play to PLAYS. Use the task's ordinary seed and status arguments. Example only

```python
{"name": "close_gap", "args": ["-Seed=17", "-StatusFile={out}/status.jsonl"],
 "route": {"fps": 60, "frames": 360, "states": {
    "start": [
        {"when": [["present", "==", 0]]},
        {"when": [["range_cm", ">", 140]], "hold": ["W"]},
        {"when": [], "hold": ["LeftMouseButton"], "goto": "recover"}],
    "recover": [{"when": [["age", ">=", 30]], "goto": "done"}],
    "done": []}}}
```

Conditions in one rule must all hold. Compare a field to a number with <, <=, >, >=, == or !=.
First match wins. The selected keys replace the held set. No match releases all keys.
Transitions take effect next frame. Frame and age in the state count from zero. The final frame
always releases keys. Maximum 7200 frames, 1 to 120 fps. Budget all attempts inside the grader limit.
Choose strategies and limits from the game's design. Never hardcode one submission's path or identifiers.

## Evidence required before accepting scores

1. Record intended preconditions, the input, expected consequence and an opposite control per item.
   Compare decisions.jsonl, route.json, status, actual input effects and independent evidence.
   "complete" only means all steps exchanged. It does not imply reaching the target or winning.
2. Repeat each critical play from a fresh start twice. Use `reactive.verify(plan, play.folder)`
   to recompute decisions from observations. Compare the returned sequences, transitions and
   decisions on scored items. Change legal spacing or timing and demonstrate a second valid success
   with the same policy. Break or withhold the action and require the predicted loss.
3. Distinguish missed preconditions, failed actions, absent effects and infrastructure faults.
   When independent play succeeds where the grader fails, reproduce it, identify the first divergence
   and resolve it before locking. Never award a point for a replay supplied by the solver alone.
   If a probe is unfair, fix it for all builds and repeat affected plays, including controls.
   If it needs a new public contract, reopen the appropriate lock first.
4. Keep reachability, repeatable success and quality separate. Inspect legitimate alternatives
   and negative controls together. Never tune the policy to hit a target model score.
