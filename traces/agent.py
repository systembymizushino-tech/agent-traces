"""Run an LLM as a debugging agent on a FixBench task, recording its trace in the same format as the
reference traces, so the replay checker scores both the same way.

  python -m traces.agent T005 [T006 ...] --attempts 1        (needs GEMINI_API_KEY; standard library only)"""
import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .env import TOOLS, ToolError, Workspace

ROOT = Path(__file__).resolve().parent.parent
MAX_STEPS = 30

INSTRUCTIONS = """You are a software engineer debugging a production issue in a Python service. You work only through
these tools, one call per turn:
{tools}

Every turn, reply with JSON:
- thought: your reasoning for this step
- hypotheses: your current list of hypotheses, each with id, claim, status (open / supported / ruled_out) and, when
  supported or ruled out, because (the evidence)
- evidence: lines you have ALREADY been shown that support this step, each with path, line number and an exact quote
- tool and args: the one tool call to make now. args always has every field; set the ones this tool does not use
  to "" (text) or 0 (numbers). For edit_file, old must be copied exactly from the file, including indentation.

Work like a careful engineer: find evidence in the logs and code before changing anything, consider more than one
explanation and rule out the wrong ones with evidence, make the smallest correct fix in the orderdesk package, add a
regression test if you can, run the tests after your last edit, then call finish with the root cause.

The task:
{task}"""

ARG_FIELDS = {
    "list_files": ["path"], "read_file": ["path", "start", "end"], "grep": ["pattern", "path"],
    "run_tests": [], "edit_file": ["path", "old", "new"], "finish": ["root_cause", "summary"],
}
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "thought": {"type": "STRING"},
        "hypotheses": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "id": {"type": "STRING"}, "claim": {"type": "STRING"},
            "status": {"type": "STRING", "enum": ["open", "supported", "ruled_out"]},
            "because": {"type": "STRING"}}, "required": ["id", "claim", "status"]}},
        "evidence": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING"}, "line": {"type": "INTEGER"}, "quote": {"type": "STRING"}},
            "required": ["path", "line", "quote"]}},
        "tool": {"type": "STRING", "enum": list(TOOLS)},
        "args": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING"}, "start": {"type": "INTEGER"}, "end": {"type": "INTEGER"},
            "pattern": {"type": "STRING"}, "old": {"type": "STRING"}, "new": {"type": "STRING"},
            "root_cause": {"type": "STRING"}, "summary": {"type": "STRING"}},
            # every field is required so the model cannot silently drop one; unused fields are "" or 0
            "required": ["path", "start", "end", "pattern", "old", "new", "root_cause", "summary"]},
    },
    "required": ["thought", "hypotheses", "evidence", "tool", "args"],
}


def _env():
    for f in (ROOT / ".env", ROOT.parent / "fixbench" / ".env", ROOT.parent / "judge-study" / ".env"):
        if f.exists():
            for line in f.read_text(encoding="utf-8-sig").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"\''))
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("Set GEMINI_API_KEY in agent-traces/.env")
    return os.environ["GEMINI_API_KEY"]


def pick_model(key):
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                                 headers={"x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=60) as r:
        names = [m["name"].removeprefix("models/") for m in json.load(r).get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("preview", "exp", "image", "tts", "audio", "live", "latest")
    ok = [n for n in names if n.startswith("gemini-") and "flash-lite" in n and not any(b in n for b in bad)]
    ver = lambda n: float((re.match(r"gemini-(\d+(?:\.\d+)?)", n) or [0, 0])[1])
    if not ok:
        raise SystemExit("no Flash-Lite model; set GEMINI_MODEL")
    return max(ok, key=lambda n: (ver(n), -len(n)))


def ask(key, model, contents, temperature):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({"contents": contents, "generationConfig": {
        "temperature": temperature, "responseMimeType": "application/json", "responseSchema": SCHEMA}}).encode()
    for attempt in range(9):
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                data = json.load(r)
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except urllib.error.HTTPError as e:
            detail = e.read().decode()[:300]
            if e.code == 429 and "per day" in detail.lower():
                raise SystemExit(f"daily quota for {model} used up; rerun tomorrow (finished traces are kept)")
            if e.code in (429, 500, 503) and attempt < 8:
                time.sleep(min(90, 5 * 2 ** attempt)); continue
            raise SystemExit(f"Gemini error {e.code}: {detail}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, KeyError, IndexError):
            time.sleep(15)
    raise SystemExit("Gemini unreachable")


def clean_args(tool, args):
    return {k: v for k, v in (args or {}).items()
            if k in ARG_FIELDS.get(tool, []) and v not in (None, "") and not (k in ("start", "end") and v == 0)}


def run(task, key, model, temperature):
    ws = Workspace(task)
    prompt = INSTRUCTIONS.format(tools="\n".join(f"- {d}" for d in TOOLS.values()), task=ws.task_text())
    contents = [{"role": "user", "parts": [{"text": prompt}]}]
    steps, invalid, fails, last_call, stuck = [], 0, 0, None, False
    try:
        for _ in range(MAX_STEPS):
            text = ask(key, model, contents, temperature)
            contents.append({"role": "model", "parts": [{"text": text}]})
            try:
                step = json.loads(text)
                step["raw_args"] = step.get("args")
                step["args"] = clean_args(step.get("tool"), step.get("args"))
            except (json.JSONDecodeError, AttributeError):
                invalid += 1
                contents.append({"role": "user", "parts": [{"text": "Observation: ERROR: reply was not valid JSON"}]})
                continue
            try:
                obs = ws.call(step["tool"], step["args"])
            except (ToolError, TypeError, ValueError) as e:
                obs = f"ERROR: {e}"
            steps.append(step)
            call = (step["tool"], json.dumps(step["args"], sort_keys=True))
            fails = fails + 1 if obs.startswith("ERROR") and call == last_call else (1 if obs.startswith("ERROR") else 0)
            last_call = call
            if fails >= 3:
                stuck = True
                print(f"  {task}: same failing call 3 times in a row; stopping", flush=True)
                break
            print(f"  {task} step {len(steps)}: {step['tool']} {json.dumps(step['args'])[:90]}", flush=True)
            if step["tool"] == "finish":
                break
            contents.append({"role": "user", "parts": [{"text": f"Observation:\n{obs}"}]})
            time.sleep(4)
    finally:
        ws.close()
    return {"task": task, "author": model, "temperature": temperature, "invalid_replies": invalid,
            "stuck": stuck, "hit_step_limit": not stuck and (not steps or steps[-1]["tool"] != "finish"), "steps": steps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks", nargs="*", default=[f"T{i:03d}" for i in range(1, 11)])
    ap.add_argument("--attempts", type=int, default=1)
    ap.add_argument("--temperature", type=float, default=0.7)
    a = ap.parse_args()
    key = _env()
    model = os.environ.get("GEMINI_MODEL") or pick_model(key)
    out = ROOT / "model" / model
    out.mkdir(parents=True, exist_ok=True)
    print("model:", model, "->", out, flush=True)
    for task in a.tasks:
        for i in range(1, a.attempts + 1):
            f = out / f"{task}-a{i}.json"
            if f.exists():
                continue
            trace = run(task, key, model, a.temperature)
            f.write_text(json.dumps(trace, indent=1), encoding="utf-8")
            print(f"{task} a{i}: {len(trace['steps'])} steps saved", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
