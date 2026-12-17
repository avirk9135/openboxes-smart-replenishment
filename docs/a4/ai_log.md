# Assignment 4: AI coding log

Tool: Claude (model Claude Opus 5.5) in the Claude app, used by Muhammad Ali on
17 December 2026. The tool worked in a clone of this repository with shell access.

## Prompt (word for word)

    solve assignment 4

The assignment brief (SCD-Assignment-04.pdf) and the Assignment 1 to 3 reports were the files
the tool read. A second message, "if not check on github", told it to clone the repository.

## Raw output and what happened to it

| Step | Output of the tool | Result | Why |
|---|---|---|---|
| 1 | Test set builder and pass rule (commit 86076e4) | Accepted | Committed before any run |
| 2 | Evaluation runner and comparison script (c579df3) | Edited | Ruff found 19 style findings; fixed in 899adb0, no change in behaviour |
| 3 | V2 change, first version: `docs/a4/raw_output.diff` | Edited | Regression run: TC-48 report time rose from 0.11 s to 0.51 s (D-06). The tool replaced the Python loop over the whole history with one grouped SQL query: 0.20 s |
| 4 | Screen changes (S04, S08 name the rule in use) | Accepted | TC-60 |
| 5 | TC-23 wording "average used" | Edited | Still passed on V2 but no longer true; now asserts the blocked figure is not used |
| 6 | Tests TC-54 to TC-60 | Accepted | All passed on the first run |

Every edit in this table was also made by the tool, after a test or the linter showed the
problem. Both members must read the code before the viva.
