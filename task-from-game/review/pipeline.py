# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema==4.25.1", "rfc8785==0.1.4"]
# ///
"""Run local review from the task-from-game kit."""

import argparse
import json
import sys
from pathlib import Path

import jsonschema

# Keep the release directory stable across different Python installations.
sys.dont_write_bytecode = True

from campaign import Campaign
from desk import prepare, serve
from records import ASSETS, digest, read, save
from review import load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "stage",
        choices=(
            "setup",
            "discover",
            "desk",
            "lock",
            "scores",
            "refine",
            "matrix",
            "export",
        ),
    )
    parser.add_argument("--approve", help="Exact digest printed by the preview")
    args = parser.parse_args()
    root = args.folder.resolve()
    if args.stage == "setup":
        root.mkdir(parents=True, exist_ok=False)
        cfg = read(ASSETS / "campaign.json")
        cfg.update(
            kit=str(ASSETS.parent),
            python=str(ASSETS.parent / "template/tests/python/python.exe"),
        )
        save(root / "campaign.json", cfg)
        print(root / "campaign.json")
        return
    flow = Campaign(root)
    if args.stage in ("desk", "lock", "scores"):
        snapshot = root / flow.result("playlist")["snapshot"]
        rows, _ = load(snapshot)
        playlist = read(flow.folder("playlist") / "playlist.json")
        arguments = (
            snapshot,
            rows,
            playlist,
            flow.cfg["reviewer"],
            args.stage == "scores",
        )
        if args.stage == "desk":
            serve(*arguments)
        elif args.stage == "scores":
            serve(*arguments, flow.scores())
        else:
            print(prepare(*arguments, finalize=True))
        return
    plan = flow.plan(args.stage)
    if not args.approve:
        print(json.dumps(plan, indent=2))
        print("Preview only. Approval digest", digest(plan))
        return
    result = flow.execute(args.stage, args.approve)
    print(json.dumps(result, indent=2))
    if result.get("failed_controls"):
        raise ValueError("matrix has failed controls")
    if args.stage == "refine" and not result["ready_for_human"]:
        print("Reviewers have unresolved concerns. Check each one before continuing.")
    if args.stage == "export":
        print("Local ZIP for Stage 6", flow.folder("export") / "task.zip")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        StopIteration,
        jsonschema.ValidationError,
    ) as error:
        print("HOLD", str(error).split("\n")[0], file=sys.stderr)
        sys.exit(1)
