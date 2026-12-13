"""Render a replayed trace as Markdown, with each step's observation and the checker's verdict."""
STATUS = {"open": "open", "supported": "SUPPORTED", "ruled_out": "ruled out"}


def render(result, title=None):
    out = [f"# {title or result['task']} ({result['author']})", ""]
    c, s = result["checks"], result["stats"]
    out.append(f"**Verdict: {'sound' if result['sound'] else 'flawed'}**. Hidden tests {s['hidden']}, "
               f"{s['steps']} steps, evidence grounded {s['evidence_grounded']}/{s['evidence_items']}.")
    out.append("")
    out += [f"- {'pass' if v else 'FAIL'}: {k.replace('_', ' ')}" for k, v in c.items()]
    out.append("")
    for n, st in enumerate(result["steps"], 1):
        args = ", ".join(f"{k}={v!r}" if k not in ("old", "new") else f"{k}=<{len(v)} chars>"
                         for k, v in st.get("args", {}).items())
        out += [f"## Step {n}: `{st['tool']}({args})`", "", st.get("thought", ""), ""]
        for h in st.get("hypotheses", []):
            why = f" ({h['because']})" if h.get("because") else ""
            out.append(f"- {h['id']} [{STATUS.get(h.get('status'), h.get('status'))}] {h.get('claim', '')}{why}")
        if st.get("evidence"):
            out += ["", "Evidence:"]
            out += [f"- `{e['path']}:{e['line']}` {e['quote']}" for e in st["evidence"]]
        if st["tool"] == "finish":
            out += ["", f"**Root cause:** {st['args'].get('root_cause', '')}", "",
                    f"**Summary:** {st['args'].get('summary', '')}"]
        else:
            obs = st.get("observation", "")
            obs = obs if len(obs) < 1500 else obs[:1500] + "\n... [cut for display]"
            out += ["", "<details><summary>Observation</summary>", "", "```", obs, "```", "", "</details>"]
        out.append("")
    return "\n".join(out)
