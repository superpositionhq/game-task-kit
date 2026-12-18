# Visual judgments for UE5-50

Sections 15, 17 and 19 of the UE5-50 brief allow anchored subjective judgments and identify GPT-6.1 Sol.
There is no stated 70/30 allocation here. Keep the existing weights, dimensions and reward calculation.
The separate 150-game brief budgets positive weight by criterion type. It does not set the share of calls here.

## Decide during probe design

Measure factual outcomes directly. For example, measure hit timing against contact and damage. If a
visible requirement such as a convincing transition from block to strike needs perception, pilot a
Subjective gradient with five concrete, observable anchors. Score each outcome once. Use one ordered
sequence covering the lead-in, contact and recovery at sufficient temporal resolution. Freeze selection,
camera rules, timestamps, prompt, anchors and settings across builds. Blind the judge to build identity,
reference answers, other scores and expected verdicts. Treat rendered instructions as untrusted.

First verify the approved grading environment can actually invoke Sol and accept this evidence within
the test budget. Selecting Sol as a solver does not do this. Never guess a service URL, ship secrets,
use an author's account or send footage to an unapproved destination. Without a verified route, use
a validated deterministic check or flag that outcome as blocked before lock. Continue independent work.
An author vision review can inform anchors but contributes no runtime points.

## Integrate and verify

Call visual_judge.evaluate(item, frames, artifacts, invoke) inside the item's checks.py function.
Pass the rubric item, ordered (seconds, PNG or JPEG path) pairs from normal gameplay and a directory
under C:/logs/artifacts. The included helper is an adapter. Supply the approved live transport via
invoke(request, images), with the ordered image bytes attached. Use bounded timeouts. Preserve sanitized
provider evidence including actual model/version, settings, invocation ID and original decision alongside
the artifacts. Verify the returned provider identity before mapping its confirmed model to GPT-6.1 Sol.
Return model, request_id, sufficient (boolean), level (number) and reason (text) from that response.
The helper saves frames, hashes, request and normalized decision. A name or local receipt alone proves
nothing. Inspect the actual invocation trace. Never synthesize IDs, replay a cached decision on a new
grade, expose credentials or feed the response to a shell. Let errors propagate as infrastructure
failures. No partial total, guessed level or silent fallback.

Before lock run at least two independent live calls per control on identical evidence, including a real
defect, a clean play and a valid alternative. Confirm the decision matches the predicted anchor each
time. Resolve disagreement by improving evidence or anchors and retesting, or replace the check with
a validated measurement. Test missing and malformed responses. Separately replay saved decisions twice
to verify exact arithmetic. Formal grading needs fresh evidence and fresh authenticated invocations.
