"""python -m traces replay gold/*.json [--out results.json]    check traces, one line per trace
python -m traces render gold/*.json --out-dir rendered/      Markdown view of each trace"""
import argparse
import json
import sys
from pathlib import Path

from .replay import replay


def cmd_replay(a):
    results = []
    for f in a.files:
        r = replay(json.loads(Path(f).read_text(encoding="utf-8")))
        failed = [k for k, v in r["checks"].items() if not v]
        s = r["stats"]
        print(f"{Path(f).name:28s} {'SOUND' if r['sound'] else 'FLAWED':6s} steps={s['steps']:2d} "
              f"evidence={s['evidence_grounded']}/{s['evidence_items']} hidden={s['hidden']} "
              f"{'failed: ' + ', '.join(failed) if failed else ''}")
        for e in s["evidence_not_found"]:
            print(f"     not found: step {e['step']} {e['path']}:{e['line']} {e['quote'][:70]!r}")
        for e in s["evidence_unseen"]:
            print(f"     not seen yet: step {e['step']} {e['path']}:{e['line']}")
        for st in r["steps"]:
            if not st["ok"]:
                print(f"     tool error: {st['tool']} -> {st['observation'][:120]}")
        results.append(r)
    if a.out:
        Path(a.out).write_text(json.dumps(results, indent=1))
    sys.exit(0 if all(r["sound"] for r in results) else 1)


def cmd_render(a):
    from .render import render
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    for f in a.files:
        r = replay(json.loads(Path(f).read_text(encoding="utf-8")))
        (out / (Path(f).stem + ".md")).write_text(render(r, Path(f).stem), encoding="utf-8")
        print("wrote", out / (Path(f).stem + ".md"))


def main():
    ap = argparse.ArgumentParser(prog="python -m traces")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("replay"); s.add_argument("files", nargs="+"); s.add_argument("--out"); s.set_defaults(f=cmd_replay)
    s = sub.add_parser("render"); s.add_argument("files", nargs="+"); s.add_argument("--out-dir", required=True)
    s.set_defaults(f=cmd_render)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
