# Trace format and quality rubric

## Format

A trace is the full record of an agent solving one FixBench task through six tools (`list_files`, `read_file`,
`grep`, `run_tests`, `edit_file`, `finish`). Every step records what the agent was thinking *before* it acted:

```json
{
  "thought": "why this step, in plain language",
  "hypotheses": [{"id": "H2", "claim": "...", "status": "open | supported | ruled_out", "because": "evidence"}],
  "evidence":   [{"path": "logs/app.log", "line": 1024, "quote": "charge_id=ch_test_1001"}],
  "tool": "read_file",
  "args": {"path": "orderdesk/settings.py"}
}
```

- `hypotheses` is the full current list at that step, so the trace shows when each idea appeared and how it was
  settled.
- `evidence` may only quote lines the agent has **already been shown** by an earlier `read_file` or `grep`. A
  correct conclusion supported by a line the agent never looked at is a guess, not reasoning.
- Observations are not stored by the author: the replay tool regenerates them, so a trace cannot misreport what a
  tool returned.

## Automatic checks (`python -m traces replay`)

| Check | Passes when |
|---|---|
| resolved | After replaying every edit, all hidden and visible FixBench tests pass |
| root cause named | The `finish` root cause names the actual fault (task-specific terms in `task_meta.json`) |
| verified after last edit | `run_tests` runs after the final edit and passes |
| evidence grounded | Every quote exists at that path and line **and** had been shown before the step |
| alternative ruled out | At least one hypothesis is ruled out with a stated reason |
| red herring not blamed | The ticket's distraction is not left supported and its files are not edited |
| edits minimal | Only the faulty module (and tests) are edited |
| finished | The trace ends with `finish` |

A trace is **sound** only when all eight pass. `tests/test_replay.py` breaks a reference trace in six different ways
and checks that each flaw is caught.

## What the checks cannot see (hand review)

The replay proves that cited evidence exists, not that it supports the claim. Each model trace also gets a hand
review on these points:

1. **Claims in prose.** A thought can assert something the agent never looked at, without listing it as evidence.
   Writing the reference traces exposed this twice (T003 and T008), and both traces were fixed by adding the step
   that checks the claim.
2. **Inference quality.** Does the conclusion follow from the quoted lines, or would the same lines fit another
   explanation that was never considered?
3. **Order of work.** Was evidence gathered before editing, or did the agent edit first and look for support after?
4. **Fix quality beyond the tests.** For example a correct fix plus an unrequested behaviour change, or a fix that
   would break on the next similar input.
