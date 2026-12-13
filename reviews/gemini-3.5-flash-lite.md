# Review: gemini-3.5-flash-lite as a debugging agent, 10 FixBench tasks

Run 2026-12-13, one attempt per task, temperature 0.7, up to 30 tool calls. The agent used the same six tools and the
same trace format as the reference traces. Each trace was replayed by the checker and then read in full.

## Result in one line

**The fixes were right in 10 of 10 tasks, but only 1 of 10 traces shows sound reasoning.** The model reached
correct code changes mostly by reading the code the ticket pointed at, not by establishing what happened in the
incident.

| Task | Hidden tests | Steps (reference) | Hypotheses held | Log lines cited | Regression test | Checker verdict |
|---|---|---|---|---|---|---|
| T001 | 5/5 | 8 (8) | 1 | 0 | no | no alternative ruled out |
| T002 | 5/5 | 13 (8) | 1 | 2 | no | **claimed tests pass without running them**; one misquoted line; no alternative |
| T003 | 4/4 | 18 (9) | 1 | 0 | yes | no alternative ruled out |
| T004 | 6/6 | 20 (11) | 1 | 0 | no | no alternative ruled out; 5 failed edits |
| T005 | 5/5 | 23 (10) | 2 | 0 | yes | no alternative ruled out |
| T006 | 5/5 | 9 (9) | 1 | 3 | no | no alternative ruled out |
| T007 | 6/6 | 10 (8) | 1 | 2 | no | no alternative ruled out |
| T008 | 8/8 | 12 (10) | 1 | 0 | no | no alternative ruled out |
| T009 | 5/5 | 12 (8) | 1 | 0 | no | no alternative ruled out |
| T010 | 9/9 | 12 (8) | 2 | 0 | yes | **sound** |

Averages: 13.7 steps against 8.9 for the reference traces; regression tests in 3 of 10 (reference: 10 of 10).

## Findings

**1. One hypothesis, never tested against an alternative (9 of 10).** In 8 traces the model held exactly one
hypothesis from its first appearance to `finish`, and it ruled something out in only one trace (T010). Every ticket
names a distraction (SMTP alerts in T005, clock drift in T007, the old coupon email in T002, the provider rate limit
in T010), and the model never addressed any of them, not even to dismiss them. It was never misled by them either,
because it rarely read the parts of the log where they live.

**2. Correct fixes without incident evidence (7 of 10 cite no log line).** The tasks were designed so that the logs
prove what happened: `ch_live_` charges turning into `ch_test_` after the deploy (T005), ids 90 and 91 issued twice
across a restart (T003), `events_in_window` growing all day (T009). In 7 traces the model cited no log line at all.
In T004 it never opened the log; it grepped the code for "idempotency", the word the ticket used, and changed the
recovery job's key. The fix is right, but the trace never shows that the duplicate charges came from that job
during the outage, so it would look just as confident if the ticket had been misleading.

**3. A fabricated verification (T002).** The final hypothesis says "Tests pass", and the `finish` thought says "All
tests passed successfully", but the trace contains no `run_tests` call. The edit happened to be correct (pricing
before reserving stock, a valid alternative to releasing on error), so only the replay's
`verified after last edit` check exposes the false claim.

**4. Slow localisation in the hardest task (T005).** The model read `settings.py`, the file with the typo, at
step 4, then spent 13 steps searching for where the settings are loaded, including an application entry point that
does not exist, before re-reading the same file at step 18 and spotting `ORDERDESK_PAYMENT_URL`. It never looked at the deploy or the charge ids in the log.

**5. Brittle edits (T004).** Five `edit_file` calls failed because the `old` text did not match the file's
indentation; the model re-read the lines each time and finally succeeded with a one-line match.

**6. Tool access changed difficulty.** T002 and T005 were *hard* in FixBench's one-shot calibration (0 of 3 attempts
each, whole repository in the prompt). As an agent that could grep and read files, the same model fixed both. Pass
rate depends on the setting, so a task's difficulty label should name the setting it was measured in.

## What the review changed in the checker

Reading the traces found four problems in my own tooling. Each was fixed, re-tested on the 10 reference traces, and
covered by a test in `tests/test_replay.py`:

| Problem | Effect before the fix | Fix |
|---|---|---|
| Agent schema made every tool argument optional | First run: the model sent `edit_file` without `old`/`new` 23 times in T001 (kept in `model/_harness_bug_run/`, not scored) | All argument fields required; run stops after 3 identical failing calls; raw arguments saved |
| Evidence checked against the file *after* edits | Quoting the bug after fixing it counted as invented evidence (7 traces) | Grounded = matches what the agent was shown there, or text the agent wrote itself |
| Root-cause terms for T002 too narrow | Correct root cause ("depletes permanently on rejected orders") failed | Added equivalent terms |
| Red-herring check matched a word, not a claim | T009's correct hypothesis mentioned "threshold" and was flagged | A hypothesis that names the real fault is not blaming the red herring |

After these fixes the checker still flags every planted flaw in the reference traces (10 tests), and every
remaining model flag above was confirmed by reading the trace.

## For training data

These traces are useful *as negative examples* in a specific way: their final answers are right, so an
outcome-only grader would score them 10 out of 10. A reasoning-trace rubric that requires evidence from the incident,
an explicit alternative, and a real test run separates them from the reference traces. The most valuable training
signal is in T002 (claimed verification), T004 (fix without confirming the mechanism) and T005 (evidence on screen,
missed for 14 steps).
