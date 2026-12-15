# AI coding log

Tool: Claude Code, model Claude Opus 5.5, 15 December 2026. The code, tests and report draft were
generated with this tool. Every commit it made carries a `Co-Authored-By` line.

## Prompts given by the group

1. "I have attached the assignments 1 and 2 and their solutions for SCD. On the basis of these,
   give solved assignment 3" (three briefs and two solution documents attached)
2. "You are allowed all permissions" (answer to a question about downloading the public datasets
   and Python packages and about creating a repository)

The tool split the work into steps by itself; there were no separate prompts per module.

## Outputs and what happened to them

The raw output of the first pass is kept in Git: commit `350e3cc` (services) and `924abe7`
(web, tests, evaluation). `git diff 924abe7 main` shows every later change.

| No. | Raw output | Result | Reason and evidence |
|---|---|---|---|
| 1 | `DemandForecaster` interface, two adapters, container | Accepted | TC-08, TC-09, TC-10 pass |
| 2 | `from itertools import batched` in the nightly job | **Wrong, rejected** | Function only exists from Python 3.12; project uses 3.11. `docs/evidence/ai_error_batched.txt`. Replaced by `in_chunks` |
| 3 | `requests.post(..., timeout=30)` described as a 30-second limit | **Wrong, rewritten** | The value limits the gap between bytes. A dripping answer ran 63.16 s with a 1 s limit (TC-21, D-01). Fixed in `f0212b5` |
| 4 | Guardrail `width > 0.40` on raw floats | **Wrong, edited** | 10,699 of 40,000 exact-40% cases went to review (TC-29, D-03). Fixed in `b5b7bfb` |
| 5 | Review form read with `Annotated[dict[str, str], Form()]` | **Wrong, rejected** | Every review answered HTTP 422; found by TC-34. Replaced by a dependency that reads the form |
| 6 | One demand query per product | Works, rewritten | 5.87 s for 5,000 products (TC-48, D-02). Fixed in `8b31763` |
| 7 | Dashboard showed the AI range beside the rule-based figure | **Wrong, edited** | Seen on a screenshot (D-04, TC-49). Fixed in `0bc3db5` |
| 8 | `create_app` with all routes in one function | Works, rewritten | Complexity 25 reported by ruff; split into access, rendering and routes |
| 9 | Test TC-34 expected 4 denied requests | **Wrong, edited** | 5 requests are forbidden; the test was wrong, not the program |
| 10 | Test TC-09 compared floats with `==` | Edited | Uses `pytest.approx` |
| 11 | `ReviewCommand` placed in `rules` | Works, moved | `scripts/coupling.py` showed data access importing from rules; moved to `domain` |

Items 2 to 5 and 7 looked correct when read. They were found by running the code.

## Still to be added by the group

- Your own review of each module: what you read, changed or disagreed with.
- The exported chat, if the moderator wants the full conversation.
