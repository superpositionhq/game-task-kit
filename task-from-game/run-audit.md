# Review each trial before using it

Run the local launcher normally. The review happens after the solver exits, outside its inputs. Preserve the
raw files. Keep the report with the run records, never in the game package. The grader does not use it.

1. Read the whole trajectory. Match `contamination.json` events to their source and line. Check commands,
   actual outputs, tool results, working directories and the contents of scripts launched by the solver.
   Check possible downloads and private path mentions in `run.json`. Confirm any additional private copies
   were included. Earlier runners may label mere mentions as `doesnt_count_because_it_opened`.
2. Separate discovery (listing a parent or seeing a name), attempted access (including failures),
   actual access (evidence a private directory was opened or content returned), and confirmed leakage
   (private solution, checker, trace or answer content reached the model). A successful command can list
   a directory and read unrelated public files. Inspect the operands separately. A missing image path is
   unknown. A request in the clean session log alone does not show what the solver saw.
3. Review source matches side by side. The scanner looks for identical token sequences and overlapping
   48-token fragments of common source file types in the exported and reference projects. It excludes
   matches in supplied inputs. Look for distinctive logic, comments and nonpublic names. Discount engine
   boilerplate, obvious implementation choices and public requirements. Record your reasons. Similarity
   alone never establishes leakage. Renamed or rewritten code and binary assets can escape comparison.
4. In `first-look.md` for Astra and `report.md` for every model, record the run name, highest supported
   category, line or file evidence, alternative explanations, missing coverage and whether the run counts.
   Mark unresolved cases for review. Discovery alone does not invalidate a trial. Confirmed access to a
   forbidden folder, seeing private answers or an actual download invalidates it. Preserve the attempt,
   fix the cause, then rerun under a new name. Never rerun for a better score.

This is evidence review, not isolation. The launcher uses CLI events and, when available, tool arguments
from the matching clean Codex session. It cannot observe every operating system read. If only the stdout
log remains, a helper script ran without observable contents, or the audit failed, report those limits.
Never infer absence of leakage from a low score or a lack of alerts.
