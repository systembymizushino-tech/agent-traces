"""The agent's tool environment: a FixBench task workspace plus six tools.

Both hand-written reference traces and model traces act only through these tools, so the replay checker can rerun any
trace step by step and see exactly what the agent saw."""
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

FIXBENCH = Path(os.environ.get("FIXBENCH_DIR", Path(__file__).resolve().parents[2] / "fixbench"))
if str(FIXBENCH) not in sys.path:
    sys.path.insert(0, str(FIXBENCH))
from harness.__main__ import build_workspace, find_task, load_meta, run_pytest, score  # noqa: E402

TOOLS = {
    "list_files": "list_files(path='.') -> every file under path (logs included)",
    "read_file": "read_file(path, start=1, end=start+79) -> numbered lines start..end (max 120 lines)",
    "grep": "grep(pattern, path='.') -> up to 40 matching lines as path:line: text (Python regex, case-insensitive)",
    "run_tests": "run_tests() -> result of the visible test suite (tests/)",
    "edit_file": "edit_file(path, old, new) -> replace the exact text old (must occur once) with new",
    "finish": "finish(root_cause, summary) -> end the task with your root cause and a summary of the fix",
}
MAX_CHARS = 6000


class ToolError(Exception):
    pass


class Workspace:
    def __init__(self, task_id):
        self.task_id = task_id
        self.task_dir = find_task(task_id)
        self.meta = load_meta(self.task_dir)
        self._tmp = tempfile.mkdtemp(prefix=f"trace-{task_id}-")
        self.root = build_workspace(self.task_dir, Path(self._tmp) / "ws")
        self.edited = set()

    def close(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def task_text(self):
        return (self.root / "TASK.md").read_text(encoding="utf-8")

    def _path(self, p):
        full = (self.root / (p or ".")).resolve()
        if self.root.resolve() not in (full, *full.parents):
            raise ToolError(f"path outside the workspace: {p}")
        return full

    def lines(self, path):
        f = self._path(path)
        if not f.is_file():
            raise ToolError(f"no such file: {path}")
        return f.read_text(encoding="utf-8").splitlines()

    # ---- tools -------------------------------------------------------------------------------------------------
    def list_files(self, path="."):
        base = self._path(path)
        files = sorted(str(p.relative_to(self.root)).replace("\\", "/") for p in base.rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts and p.name != "TASK.md")
        return "\n".join(files) or "(no files)"

    def read_file(self, path, start=1, end=None):
        lines = self.lines(path)
        start = max(1, int(start or 1))
        end = min(len(lines), int(end) if end else start + 79, start + 119)
        if start > len(lines):
            raise ToolError(f"{path} has only {len(lines)} lines")
        body = "\n".join(f"{i:5d}  {lines[i - 1]}" for i in range(start, end + 1))
        return f"{path} lines {start}-{end} of {len(lines)}\n{body}"

    def grep(self, pattern, path="."):
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error as e:
            raise ToolError(f"bad regex: {e}")
        base = self._path(path)
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file()
                                                     and "__pycache__" not in p.parts and p.name != "TASK.md")
        hits, total = [], 0
        for f in files:
            rel = str(f.relative_to(self.root)).replace("\\", "/")
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    total += 1
                    if len(hits) < 40:
                        hits.append(f"{rel}:{i}: {line[:220]}")
        more = f"\n... {total - 40} more matches" if total > 40 else ""
        return ("\n".join(hits) + more) if hits else "(no matches)"

    def run_tests(self):
        passed, total, failed = run_pytest(self.root, self.root / "tests")
        return f"{passed}/{total} visible tests passed" + (f"; failed: {', '.join(failed)}" if failed else "")

    def edit_file(self, path, old, new):
        f = self._path(path)
        if not f.is_file():
            raise ToolError(f"no such file: {path}")
        text = f.read_text(encoding="utf-8")
        n = text.count(old) if old else 0
        if n != 1:
            raise ToolError(f"old text found {n} times in {path}; it must occur exactly once")
        f.write_text(text.replace(old, new, 1), encoding="utf-8")
        self.edited.add(str(Path(path).as_posix()))
        return f"edited {path}"

    def finish(self, root_cause="", summary=""):
        return "finished"

    def call(self, tool, args):
        if tool not in TOOLS:
            raise ToolError(f"unknown tool {tool}")
        out = getattr(self, tool)(**(args or {}))
        return out if len(out) <= MAX_CHARS else out[:MAX_CHARS] + f"\n... [truncated, {len(out)} chars]"

    def hidden_score(self):
        return score(self.task_dir, self.root)
