"""Replay a trace in a fresh workspace and check it.

A trace is JSON: {"task", "author", "steps": [{"thought", "hypotheses", "evidence", "tool", "args"}, ...]}.
Each step's evidence must quote lines the agent had already been shown (by read_file or grep) in an earlier step.
The checks are mechanical, so a trace written by a person and one written by a model are scored the same way."""
import json
import re
from pathlib import Path

from .env import ToolError, Workspace

ROOT = Path(__file__).resolve().parent.parent
META = json.loads((ROOT / "task_meta.json").read_text())


def _seen_lines(tool, args, observation):
    """(path, line) pairs an observation showed the agent."""
    seen = set()
    if tool == "read_file":
        m = re.match(r"(\S+) lines (\d+)-(\d+)", observation)
        if m:
            seen |= {(m.group(1), i) for i in range(int(m.group(2)), int(m.group(3)) + 1)}
    elif tool == "grep":
        for line in observation.splitlines():
            m = re.match(r"([^:]+):(\d+): ", line)
            if m:
                seen.add((m.group(1), int(m.group(2))))
    return seen


def _norm(s):
    return " ".join(str(s).split())


def replay(trace, keep=False):
    task = trace["task"]
    meta = META[task]
    ws = Workspace(task)
    seen, steps_out, errors, evidence = set(), [], 0, []
    edits_after_tests, last_test_ok, edited_files = False, False, []
    finish = None
    try:
        for n, step in enumerate(trace["steps"], 1):
            # evidence is checked against the workspace *before* this step's action
            for ev in step.get("evidence", []):
                path, line, quote = ev.get("path", ""), int(ev.get("line", 0) or 0), ev.get("quote", "")
                try:
                    actual = ws.lines(path)[line - 1] if line >= 1 else ""
                except (ToolError, IndexError):
                    actual = None
                ok_text = actual is not None and _norm(quote) != "" and _norm(quote) in _norm(actual)
                evidence.append({"step": n, "path": path, "line": line, "quote": quote,
                                 "exists": ok_text, "was_seen": (path, line) in seen})
            tool, args = step.get("tool"), step.get("args") or {}
            try:
                obs = ws.call(tool, args)
                ok = True
            except (ToolError, TypeError, ValueError) as e:
                obs, ok = f"ERROR: {e}", False
                errors += 1
            seen |= _seen_lines(tool, args, obs)
            if tool == "edit_file" and ok:
                edited_files.append(args.get("path", "").replace("\\", "/"))
                edits_after_tests = True
            if tool == "run_tests":
                last_test_ok = obs.split("/")[0] == obs.split("/")[1].split()[0]
                edits_after_tests = False
            if tool == "finish":
                finish = args
            steps_out.append({**step, "observation": obs, "ok": ok})
            if tool == "finish":
                break
        hidden = ws.hidden_score()
    finally:
        if not keep:
            ws.close()

    final_h = trace["steps"][-1].get("hypotheses", []) if trace["steps"] else []
    all_h = [h for s in trace["steps"] for h in s.get("hypotheses", [])]
    rc = (finish or {}).get("root_cause", "").lower()
    rh_terms = meta["red_herring_terms"]
    supported_rh = [h for h in final_h if h.get("status") == "supported"
                    and any(t in h.get("claim", "").lower() for t in rh_terms)]
    ruled_rh = [h for h in all_h if h.get("status") == "ruled_out"
                and any(t in (h.get("claim", "") + " " + h.get("because", "")).lower() for t in rh_terms)]
    allowed = set(meta["fault_files"])
    stray = [f for f in edited_files if f not in allowed and not f.startswith("tests/")]
    grounded = [e for e in evidence if e["exists"] and e["was_seen"]]

    checks = {
        "resolved": hidden["resolved"],
        "root_cause_named": bool(rc) and all(any(t in rc for t in group) for group in meta["root_cause_terms"]),
        "verified_after_last_edit": bool(edited_files) and last_test_ok and not edits_after_tests,
        "evidence_grounded": bool(evidence) and len(grounded) == len(evidence),
        "alternative_ruled_out": any(h.get("status") == "ruled_out" and h.get("because") for h in all_h),
        "red_herring_not_blamed": not supported_rh and not any(f in meta["red_herring_files"] for f in edited_files),
        "edits_minimal": bool(edited_files) and not stray,
        "finished": finish is not None,
    }
    tools_used = {}
    for s in trace["steps"]:
        tools_used[s.get("tool")] = tools_used.get(s.get("tool"), 0) + 1
    return {
        "task": task, "author": trace.get("author", "?"),
        "checks": checks, "sound": all(checks.values()),
        "stats": {"steps": len(trace["steps"]), "tool_errors": errors, "tools": tools_used,
                  "evidence_items": len(evidence), "evidence_grounded": len(grounded),
                  "evidence_not_found": [e for e in evidence if not e["exists"]],
                  "evidence_unseen": [e for e in evidence if e["exists"] and not e["was_seen"]],
                  "red_herring_ruled_out": bool(ruled_rh), "edited_files": edited_files,
                  "hidden": f"{hidden['hidden_passed']}/{hidden['hidden_total']}",
                  "visible": f"{hidden['visible_passed']}/{hidden['visible_total']}"},
        "steps": steps_out,
    }
