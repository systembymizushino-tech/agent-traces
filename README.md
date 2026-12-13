# Agentic Reasoning Traces for Debugging Tasks

Step-by-step reasoning traces of an agent solving [FixBench](../fixbench) debugging tasks, in a format a machine can
check. Each step records the agent's thought, its current hypotheses (open, supported or ruled out, with the
reason), the evidence it relies on (exact file, line and quote), and one tool call. A replay checker reruns any trace
in a fresh copy of the task and verifies it mechanically, so reference traces and model traces are scored the
same way.

Built with an AI coding assistant; every trace and number here was checked by replaying it.

## What is here

- **10 reference traces** (`gold/`), one per FixBench task. All 10 replay as sound: every fix passes the hidden tests
  and all 100 evidence quotes match lines the agent had been shown.
- **A replay checker** (`traces/replay.py`) with 8 checks: fix resolves the task, root cause named, tests run after
  the last edit, evidence grounded, an alternative ruled out, red herring not blamed, edits limited to the faulty
  module, trace finished. `tests/test_replay.py` breaks a reference trace in 7 ways and checks that each flaw is
  caught, plus 2 cases that must *not* be flagged.
- **A Gemini agent** (`traces/agent.py`) that solves the tasks through the same tools and writes the same format.
- **A review of 10 model traces** ([reviews/gemini-3.5-flash-lite.md](reviews/gemini-3.5-flash-lite.md)).
- **Rendered traces** in `rendered/` (Markdown with each observation) for reading.

## Findings

| | Reference traces | gemini-3.5-flash-lite |
|---|---|---|
| Fix passes hidden tests | 10/10 | 10/10 |
| Sound trace (all 8 checks) | 10/10 | **1/10** |
| An alternative explicitly ruled out | 10/10 | 1/10 |
| Cites evidence from the incident logs | 10/10 | 3/10 |
| Adds a regression test | 10/10 | 3/10 |
| Mean steps | 8.9 | 13.7 |

- **Right answers, unsupported reasoning.** The model fixed every task, but held a single hypothesis in 8 of 10
  traces and never addressed a ticket's red herring. In 7 traces it cited no log line at all: it fixed the code
  the ticket pointed at without showing what happened in the incident. An outcome-only grader would give it 10/10.
- **One fabricated verification.** In T002 the model wrote "All tests passed successfully" without ever running the
  tests. Only the replay's verification check catches it.
- **Tool access changes difficulty.** T002 and T005 were hard (0/3) in FixBench's one-shot calibration; with
  grep and file reading, the same model fixed both.
- **Writing the references found two prose claims with no evidence step** (T003, T008); both were fixed by adding the
  step that checks the claim. The checker cannot see claims made only in prose, which is why the rubric keeps a hand
  review.
- **The review found four problems in my own tooling** (an agent schema that let the model drop arguments, two
  evidence rules that were too blunt, an over-literal red-herring check). Each is fixed and tested; details in the
  review.

## Run it

Needs Python 3.10+ and a checkout of `fixbench` next to this folder (or `FIXBENCH_DIR`).

```
pip install -r requirements.txt
python -m traces replay gold/*.json                 # check traces
python -m traces render gold/*.json --out-dir rendered/gold
python -m pytest                                     # checker tests
python -m traces.agent T005 --attempts 1             # run the Gemini agent (GEMINI_API_KEY in .env)
```

On Windows, `run_agent.bat` runs the agent on all 10 tasks.

## Layout

```
RUBRIC.md        trace format, the 8 automatic checks, and what needs a human reviewer
task_meta.json   per task: faulty module, root-cause terms, red herrings (from the FixBench rubrics)
gold/            reference traces
model/           model traces (model/_harness_bug_run: the first run, broken by my schema bug, not scored)
reviews/         hand review, checker results for both sets
rendered/        readable Markdown versions
traces/          env (tools), replay (checker), agent, render, CLI
```
