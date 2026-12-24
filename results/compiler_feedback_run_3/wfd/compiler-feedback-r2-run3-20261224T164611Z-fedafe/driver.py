#!/usr/bin/env python3
"""Compiler Feedback (--repairs 2) Run 3 driver for WFD after VAmPI completes.

Waits for VAmPI PID 259 to exit, then runs harness.translate_wfd with
--repairs 2 for spring-rest-example and the 8 blogapi controllers. No Lean
output is edited here; results are aggregated for reporting.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

RUN = Path(__file__).resolve().parent
ROOT = RUN.parents[3]
VAMPI_PID = 1012
VAMPI_RUN = ROOT / "results" / "raw_outputs" / "vampi_translate" / "compiler-feedback-r2-run3-20261224T164611Z-fedafe"
SAMPLES = [
    "spring-rest-example",
    "blogapi-AlbumController",
    "blogapi-CategoryController",
    "blogapi-CommentController",
    "blogapi-PhotoController",
    "blogapi-PostController",
    "blogapi-TagController",
    "blogapi-TodoController",
    "blogapi-UserController",
]
PROMPT = ROOT / "benchmarks" / "wfd" / "prompts" / "impl_translator_t1_compact.md"


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        fields = (Path("/proc") / str(pid) / "stat").read_text().split()
        if len(fields) > 2 and fields[2] == "Z":
            return False
    except OSError:
        return False
    return True


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def collect() -> dict:
    samples = []
    totals = {
        "completed": 0,
        "ok": 0,
        "fail": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "model_calls": 0,
        "llm_seconds": 0.0,
    }
    combined = []
    for sample in SAMPLES:
        rows = read_jsonl(RUN / sample / "summary.jsonl")
        item = {
            "sample": sample,
            "completed": len(rows),
            "ok": sum(1 for r in rows if r.get("ok")),
            "fail": sum(1 for r in rows if not r.get("ok")),
            "prompt_tokens": sum(r.get("prompt_tokens", 0) or 0 for r in rows),
            "completion_tokens": sum(r.get("completion_tokens", 0) or 0 for r in rows),
            "model_calls": sum(r.get("model_calls", 0) or 0 for r in rows),
            "llm_seconds": round(sum(r.get("llm_seconds", 0) or 0 for r in rows), 3),
        }
        samples.append(item)
        for k in totals:
            totals[k] += item[k]
        for r in rows:
            combined.append({"sample": sample, **r})
    return {
        "method": "Compiler Feedback",
        "run": 3,
        "repairs": 2,
        "model": "qwen4-35b-a3b-agx",
        "scope": "compile + signature/keyword check only; not behavioral oracle or frozen proof",
        "samples": samples,
        "totals": totals,
        "combined": combined,
    }


def write_progress(started: str, exits: list[dict]) -> None:
    progress = collect()
    progress["started_at"] = started
    progress["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    progress["exits"] = exits
    (RUN / "progress.json").write_text(json.dumps(progress, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest = {
        "run": 3,
        "method": "Compiler Feedback",
        "repairs": 2,
        "max_rounds_per_handler": 3,
        "model": "qwen4-35b-a3b-agx",
        "temperature": 0.2,
        "max_tokens": 4096,
        "config": "harness/config.qwen4.yaml",
        "samples": SAMPLES,
        "waits_for_vampi_pid": VAMPI_PID,
        "vampi_run": str(VAMPI_RUN.relative_to(ROOT)),
        "prompt": str(PROMPT.relative_to(ROOT)),
        "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest(),
        "scope": "compile + signature/keyword check only; not behavioral oracle or frozen proof",
        "started_at": started,
    }
    (RUN / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("=== waiting for VAmPI PID " + str(VAMPI_PID), flush=True)
    while pid_alive(VAMPI_PID):
        time.sleep(5)
    vampi_rows = read_jsonl(VAMPI_RUN / "summary.jsonl")
    print(f"=== VAmPI PID {VAMPI_PID} ended; summary_rows={len(vampi_rows)}", flush=True)
    exits = []
    for sample in SAMPLES:
        out = RUN / sample
        cmd = [
            sys.executable,
            "-u",
            "-m",
            "harness.translate_wfd",
            "--config",
            "harness/config.qwen4.yaml",
            "--sample",
            sample,
            "--repairs",
            "2",
            "--out",
            str(out),
        ]
        print(f"=== sample {sample}", flush=True)
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        exits.append({"sample": sample, "exit_code": rc})
        print(f"=== sample {sample} exit {rc}", flush=True)
        write_progress(started, exits)
    results = collect()
    results["started_at"] = started
    results["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    results["exits"] = exits
    (RUN / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (RUN / "summary.jsonl").open("w", encoding="utf-8") as fh:
        for row in results["combined"]:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("=== DONE " + json.dumps(results["totals"], ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
