"""Replay a trace in a fresh workspace and check it.

A trace is JSON: {"task", "author", "steps": [{"thought", "hypotheses", "evidence", "tool", "args"}, ...]}.
Each step's evidence must quote lines the agent had already been shown (by read_file or grep) in an earlier step, as
they read when shown: quoting a buggy line after fixing it is fine; quoting a line never shown, or text that was not
on that line, is not.
The checks are mechanical, so a trace written by a person and one written by a model are scored the same way."""
import json
import re
from pathlib import Path

from .env import ToolError, Workspace

ROOT = Path(__file__).resolve().parent.parent
META = json.loads((ROOT / "task_meta.json").read_text())


def _shown_lines(tool, args, observation):
    """{(path, line): text} for every line an observation showed the agent."""
    shown = {}
    if tool == "read_file":
        lines = observation.splitlines()
        m = re.match(r"(\S+) lines (\d+)-(\d+)", lines[0]) if lines else None
        if m:
            for row in lines[1:]:
                r = re.match(r"\s*(\d+)  (.*)$", row)
                if r:
                    shown[(m.group(1), int(r.group(1)))] = r.group(2)
    elif tool == "grep":
        for line in observation.splitlines():
            m = re.match(r"([^:]+):(\d+): (.*)$", line)
            if m:
                shown[(m.group(1), int(m.group(2)))] = m.group(3)
    return shown


def _norm(s):
    return " ".join(str(s).split())


def replay(trace, keep=False):
    task = trace["task"]
    meta = META[task]
    ws = Workspace(task)
    seen, steps_out, errors, evidence, written = {}, [], 0, [], []
    edits_after_tests, last_test_ok, edited_files = False, False, []
    finish = None
    try:
        for n, step in enumerate(trace["steps"], 1):
            # evidence is checked against the workspace *before* this step's action
            for ev in step.get("evidence", []):
                path, line, quote = ev.get("path", ""), int(ev.get("line", 0) or 0), ev.get("quote", "")
                path = path.replace("\\", "/").removeprefix("./")
                q = _norm(quote)
                shown_text = seen.get((path, line))
                try:
                    current = _norm(ws.lines(path)[line - 1]) if line >= 1 else ""
                except (ToolError, IndexError):
                    current = None
                # grounded = matches what the agent was shown there (grep output is cut at 220 chars) ...
                matches_shown = shown_text is not None and q != "" and (
                    q in _norm(shown_text) or (len(shown_text) >= 220 and _norm(shown_text)[:150] in q))
                # ... or is text the agent itself wrote with edit_file and that now sits on that line
                own_text = q != "" and current is not None and q in current and any(q in w for w in written)
                evidence.append({"step": n, "path": path, "line": line, "quote": quote,
                                 "exists": matches_shown or own_text or (current is not None and q != "" and q in current),
                                 "was_seen": matches_shown or own_text})
            tool, args = step.get("tool"), step.get("args") or {}
            try:
                obs = ws.call(tool, args)
                ok = True
            except (ToolError, TypeError, ValueError) as e:
                obs, ok = f"ERROR: {e}", False
                errors += 1
            seen.update(_shown_lines(tool, args, obs))
            if tool == "edit_file" and ok:
                edited_files.append(args.get("path", "").replace("\\", "/"))
                written.append(_norm(args.get("new", "")))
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
    names_fault = lambda text: all(any(t in text for t in g) for g in meta["root_cause_terms"])
    supported_rh = [h for h in final_h if h.get("status") == "supported"
                    and any(t in h.get("claim", "").lower() for t in rh_terms)
                    and not names_fault(h.get("claim", "").lower())]   # mentioning it beside the real fault is fine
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
