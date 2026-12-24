#!/usr/bin/env python3
"""Direct Generation (--repairs 0) driver for WFD spring-rest-example + blogapi.

Calls harness.translate_wfd once per system/sample with --repairs 0. No Lean
output is edited here; results are aggregated for reporting.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

RUN = Path(__file__).resolve().parent
ROOT = RUN.parents[3]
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
            "endpoints": [
                {
                    "handler": r.get("handler"),
                    "endpoint": r.get("endpoint"),
                    "ok": bool(r.get("ok")),
                    "rounds": len(r.get("rounds", [])),
                    "prompt_tokens": r.get("prompt_tokens", 0),
                    "completion_tokens": r.get("completion_tokens", 0),
                    "model_calls": r.get("model_calls", 0),
                    "llm_seconds": r.get("llm_seconds", 0),
                }
                for r in rows
            ],
        }
        samples.append(item)
        for k in totals:
            totals[k] += item[k]
        for r in rows:
            combined.append({"sample": sample, **r})
    return {
        "method": "Direct Generation",
        "repairs": 0,
        "model": "qwen4-35b-a3b-agx",
        "scope": "compile + signature/keyword check only; not behavioral oracle or frozen proof",
        "samples": samples,
        "totals": totals,
        "combined": combined,
    }


def main() -> int:
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest = {
        "method": "Direct Generation",
        "repairs": 0,
        "model": "qwen4-35b-a3b-agx",
        "temperature": 0.2,
        "config": "harness/config.qwen4.yaml",
        "samples": SAMPLES,
        "scope": "compile + signature/keyword check only; not behavioral oracle or frozen proof",
        "prompt": str(PROMPT.relative_to(ROOT)),
        "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest(),
        "started_at": started,
    }
    (RUN / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
            "0",
            "--out",
            str(out),
        ]
        print(f"=== sample {sample}", flush=True)
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        exits.append({"sample": sample, "exit_code": rc})
        print(f"=== sample {sample} exit {rc}", flush=True)
        progress = collect()
        progress["started_at"] = started
        progress["exits"] = exits
        progress["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        (RUN / "progress.json").write_text(json.dumps(progress, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
