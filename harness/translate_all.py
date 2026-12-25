"""Run the ReAct agent on every VAmPI translation task, then grade each run with the independent evaluator.

Usage (repo root, Windows needs PYTHONUTF8=1):
  python -m harness.translate_all --config harness/config.qwen.yaml [--only home,user_me] [--max-steps 20]

Tasks: T1_vampi_001 (user_update_email, with fixtures) + T1_translate_<endpoint> (13 others).
Writes results/raw_outputs/vampi_batch/summary.json (task, run dir, agent status, evaluator status).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .evaluate import TASKS
from .runner import write_json
from .tasks import ROOT


def last_json(text: str) -> dict:
    start = text.rfind('\n{\n  "directory"')
    return json.loads(text[start + 1:]) if start >= 0 else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("harness/config.qwen.yaml"))
    parser.add_argument("--only", help="comma-separated endpoint names (e.g. home,user_me)")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=300, help="per evaluator command, seconds")
    args = parser.parse_args()
    wanted = set(args.only.split(",")) if args.only else None
    ids = ["T1_vampi_001"] + sorted(t for t in TASKS if t.startswith("T1_translate_"))
    env = {**os.environ, "PYTHONUTF8": "1"}
    rows = []
    for task_id in ids:
        endpoint = json.loads(TASKS[task_id].read_text(encoding="utf-8"))["endpoint"]
        if wanted and endpoint not in wanted:
            continue
        print(f"=== {task_id} ({endpoint})", flush=True)
        agent = subprocess.run([sys.executable, "-m", "harness", "agent", "--config", str(args.config),
                                "--task", str(TASKS[task_id]), "--max-steps", str(args.max_steps)],
                               cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
        summary = last_json(agent.stdout)
        row = {"task_id": task_id, "endpoint": endpoint, "run": summary.get("directory"),
               "agent_status": summary.get("status", f"no summary (exit {agent.returncode})"),
               "wall_seconds": summary.get("wall_seconds")}
        if summary.get("directory"):
            graded = subprocess.run([sys.executable, "-m", "harness.evaluate", "--run", summary["directory"],
                                     "--timeout", str(args.timeout)], cwd=ROOT, env=env, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace")
            try:
                report = json.loads(graded.stdout)
                row["evaluator_status"] = report["status"]
                row["failed_checks"] = [c["name"] for c in report["checks"] if not c["ok"]]
            except (ValueError, KeyError):
                row["evaluator_status"] = f"evaluator error (exit {graded.returncode})"
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    out = ROOT / "results/raw_outputs/vampi_batch"
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "summary.json", rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
