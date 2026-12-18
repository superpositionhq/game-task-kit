"""Run one model once on a task, from a clean Codex or Claude Code, and keep everything.

    python run_model.py --task <task folder> --model gpt-6.2-astra --run astra --hours 12 --game <the maker's game folder>

A model whose name starts with "claude" runs in Claude Code, any other in Codex. It gives the model fresh inputs at
C:\\workspace, notes what the run was made from, runs it at the xhigh thinking level, stops it at the time limit, copies what it built to <task folder>\\runs\\<run>\\built, and
looks through the log for things that would spoil the run. Exit 0: the run is finished; read run.json. Exit 2: not started.

Each uses its own home, C:\\codex-clean or C:\\claude-clean, so it has none of this PC's chats, memories, settings or
instructions.
"""
import argparse
import run_audit
import review_numbers
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

WORK, MUST_NOT_EXIST = Path(r"C:\workspace"), (Path(r"C:\tests"), Path(r"C:\logs"))
CODEX_HOME, CLAUDE_HOME = Path(r"C:\codex-clean"), Path(r"C:\claude-clean")
BUILT = ("Binaries", "Intermediate", "Saved", "DerivedDataCache")
DOWNLOADS = re.compile(r"invoke-webrequest|invoke-restmethod|\bcurl(\.exe)? |\bwget |start-bitstransfer|pip3? install|"
                       r"npm (i|install) |winget |choco |git clone|https?://(?!localhost|127\.0\.0\.1)", re.I)


def stop(why):
    print(why)
    sys.exit(2)


def find(name):
    """The program, on PATH or where its installer puts it. A program installed a moment ago is not on PATH yet."""
    home = Path(os.path.expanduser("~"))
    npm = Path(os.environ.get("APPDATA", home / "AppData/Roaming")) / "npm"
    places = [home / ".local/bin" / f"{name}.exe", home / ".local/bin" / name, npm / f"{name}.cmd"]
    return shutil.which(name) or next((str(p) for p in places if p.is_file()), None)


def plain(text):
    """Paths written one way, whatever way the log escapes them."""
    return re.sub(r"[\\/]+", "/", text).lower()


def look_through(log, forbidden):
    """Lines of the log that name a forbidden path, and commands that may have downloaded something."""
    spoiled, downloads, wanted = [], [], [(p, plain(str(p)).rstrip("/")) for p in forbidden]
    for n, line in enumerate(log.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        text = plain(line)
        spoiled += [{"line": n, "path": str(p)} for p, key in wanted if re.search(re.escape(key) + r"(?![\w.-])", text)]
        if '"command' in line and (found := DOWNLOADS.search(line)):
            downloads.append({"line": n, "found": found[0]})
    return spoiled, downloads


def kill(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()
    proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--task", "--game"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--hours", type=float, default=12)
    parser.add_argument("--private-root", type=Path, action="append", default=[],
                        help="extra private game copy or task folder to flag in the log (repeatable)")
    args = parser.parse_args()
    package, out = args.task.resolve() / "package", args.task.resolve() / "runs" / args.run
    if not review_numbers.check(args.task.resolve()):
        stop("Review the public numbers before this run. No model was started.")
    if args.model.startswith("claude"):
        name, setting, clean, signed_in, sign_in = "claude", "CLAUDE_CONFIG_DIR", CLAUDE_HOME, ["auth", "status"], "auth login"
        command = ["-p", "--model", args.model, "--effort", "xhigh", "--output-format", "stream-json", "--verbose",
                   "--permission-mode", "bypassPermissions", "--disable-slash-commands", "--strict-mcp-config",
                   "--disallowedTools", "WebFetch,WebSearch"]
    else:
        name, setting, clean, signed_in, sign_in = "codex", "CODEX_HOME", CODEX_HOME, ["login", "status"], "login"
        command = ["exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "-s", "danger-full-access", "-c",
                   "model_reasoning_effort=xhigh", "-m", args.model, "-C", str(WORK), "-"]
    install = {"claude": "winget install Anthropic.ClaudeCode", "codex": "winget install OpenAI.Codex"}[name]
    agent = find(name) or stop(f"{name} is not installed. With the maker's OK, in PowerShell:  {install}")
    env = {**os.environ, setting: str(clean)}
    if out.exists():
        stop(f"{out} is already there: every run is kept, so give this one another name")
    if here := [str(p) for p in MUST_NOT_EXIST if p.exists()]:
        stop(f"move {' and '.join(here)} away first: the model must not find the checker")
    for folder in (WORK / "exports", WORK / "work"):
        if folder.exists() and any(folder.iterdir()):
            stop(f"move what is in {folder} away first")
    clean.mkdir(parents=True, exist_ok=True)
    if subprocess.run([agent, *signed_in], env=env, capture_output=True).returncode:
        stop(f"the maker has to sign in once. In PowerShell:  $env:{setting}='{clean}'; {name} {sign_in}")
    grade = [sys.executable, "-X", "utf8", str(package / "tests/grader/grade.py")]
    if subprocess.run([*grade, "--check-text"]).returncode:
        stop("The model was NOT started, because of the text: see above for where and why. No allowance was used.")
    if subprocess.run([*grade, "--check-assets"]).returncode:
        stop("The model was NOT started, because the asset check failed. See above. No allowance was used.")
    made_from = subprocess.run([*grade, "--stamp", str(out)])
    if made_from.returncode:
        stop("could not note what this run is made from")
    shutil.rmtree(WORK / "inputs", ignore_errors=True)
    shutil.copytree(package / "environment/inputs", WORK / "inputs")
    (WORK / "exports").mkdir(parents=True, exist_ok=True)
    (WORK / "work").mkdir(exist_ok=True)

    started, log, timed_out = time.time(), out / "run.jsonl", False
    with (package / "instruction.md").open("rb") as text, log.open("wb") as said, (out / "errors.txt").open("wb") as bad:
        proc = subprocess.Popen([agent, *command], stdin=text, stdout=said, stderr=bad, env=env, cwd=WORK)
        print(f"{args.model} is running; its log is {log}", flush=True)
        try:
            proc.wait(timeout=args.hours * 3600)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill(proc)
        except KeyboardInterrupt:
            kill(proc)
    if (WORK / "exports").is_dir():
        shutil.copytree(WORK / "exports", out / "built", ignore=shutil.ignore_patterns(*BUILT))
    real = Path(os.path.expanduser("~"))
    paths = run_audit.roots(args.task.resolve(), args.game.resolve(), [p.resolve() for p in args.private_root],
                            real, MUST_NOT_EXIST, Path(__file__).resolve().parent)
    mentions, downloads = look_through(log, paths.values())
    # An incomplete audit must never discard a finished run or turn into a verdict.
    try:
        audit = run_audit.report(out, package, paths, WORK, clean)
        review = {"file": "contamination.json", "status": audit["verdict"],
                  "source_matches": len(audit["source_matches"]), "gaps": len(audit["gaps"])}
    except Exception as error:
        review = {"status": "incomplete, manual review required", "error": type(error).__name__}
    version = subprocess.run([agent, "--version"], capture_output=True, text=True).stdout.strip()
    result = {"model": args.model, "thinking": "xhigh", "run_in": f"{name} {version}", "exit_code": proc.returncode,
              "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(started)),
              "minutes": round((time.time() - started) / 60, 1), "limit_hours": args.hours, "timed_out": timed_out,
              "handed_back": (out / "built/project/UEGame.uproject").is_file(),
              "private_path_mentions": mentions, "contamination_review": review,
              "look_at_these_possible_downloads": downloads}
    (out / "run.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
