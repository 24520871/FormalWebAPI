#!/usr/bin/env python3
"""Isolated Qwen pilot for the three already-packaged WFD samples.

This is a translation-only experiment (P3 + P4 + P6), not a dataset run:
no Spec/Theorem, independent spec checker, or differential oracle is claimed.
All model-generated Lean is compiled only inside the caller's sandbox.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = {
    "http-patch-spring": "HttpPatchSpring",
    "spring-rest-example": "SpringRestExample",
    "blogapi-AlbumController": "BlogapiAlbumController",
}


def prepare(destination: Path, sample: str, api: str, endpoint: dict) -> None:
    if destination.exists():
        raise FileExistsError(f"Pilot workspace already exists: {destination}")
    destination.mkdir(parents=True)
    for name in ("lean-toolchain", "lake-manifest.json", "WebApiBench/Common.lean"):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    (destination / "lakefile.lean").write_text(
        "import Lake\nopen Lake DSL\npackage «wfd-pilot»\n"
        "@[default_target]\nlean_lib WebApiBench where\n"
        "  globs := #[.andSubmodules `WebApiBench]\n", encoding="utf-8")
    for name in ("WebApiBench/Common", f"WebApiBench/{api}", f"raw/{sample}",
                 "pipeline/scripts", "pipeline/prompts"):
        shutil.copytree(ROOT / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (destination / "harness").mkdir()
    for name in ("__init__.py", "llm_client.py"):
        shutil.copy2(ROOT / "harness" / name, destination / "harness" / name)
    config = {
        "gateway": {"base_url": endpoint["base_url"], "api_key_env": endpoint["api_key_env"]},
        "models": {"model1": endpoint["model"], "model2": "not-used-in-translation-pilot"},
        "generation": {"temperature": 0.2, "max_tokens": 8192, "max_repair_rounds": 2,
                       "wall_seconds": 900, "stream": True},
        "p4": {"max_tokens": 8192, "max_prompt_chars": 400000},
        "paths": {"raw_dir": "raw", "lean_dir": "WebApiBench",
                  "prompts_dir": "pipeline/prompts", "log_dir": "pipeline/logs",
                  "dataset": "metadata/dataset.jsonl"},
    }
    (destination / "pilot-config.json").write_text(json.dumps(config, indent=2) + "\n",
                                                   encoding="utf-8")


def stage(destination: Path, sample: str, name: str) -> int:
    args = [sys.executable, "-u", "pipeline/scripts/" + name + ".py",
            "--raw", sample, "--config", "pilot-config.json"]
    env = {**os.environ, "PYTHONPATH": str(destination) +
           os.pathsep + os.environ.get("PYTHONPATH", "")}
    with (destination / (name + ".log")).open("w", encoding="utf-8") as handle:
        try:
            return subprocess.run(args, cwd=destination, env=env, stdin=subprocess.DEVNULL,
                                  stdout=handle, stderr=subprocess.STDOUT, timeout=6 * 60 * 60).returncode
        except subprocess.TimeoutExpired:
            handle.write("\nstage timed out\n")
            return 124


def translate(destination: Path, sample: str) -> dict:
    status = {"sample": sample, "stage": "hidden", "hidden_exit": None,
              "translate_exit": None, "finished_at": None}
    (destination / "status.json").write_text(json.dumps(status) + "\n", encoding="utf-8")
    status["hidden_exit"] = stage(destination, sample, "hidden")
    if status["hidden_exit"] == 0:
        status["stage"] = "translate"
        (destination / "status.json").write_text(json.dumps(status) + "\n", encoding="utf-8")
        status["translate_exit"] = stage(destination, sample, "translate")
    status["stage"] = "done"
    status["finished_at"] = datetime.now(timezone.utc).isoformat()
    (destination / "status.json").write_text(json.dumps(status) + "\n", encoding="utf-8")
    return status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key-env", required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--run-prepared", action="store_true")
    args = parser.parse_args()
    if args.prepare_only and args.run_prepared:
        parser.error("--prepare-only and --run-prepared are mutually exclusive")
    if not os.environ.get(args.api_key_env) and not args.prepare_only:
        parser.error("model API key environment variable is absent")
    out = args.out.resolve()
    if args.run_prepared:
        if not all((out / sample / "pilot-config.json").is_file() for sample in SAMPLES):
            parser.error("pilot workspaces have not been prepared")
    else:
        out.mkdir(parents=True, exist_ok=False)
        endpoint = {"base_url": args.base_url, "model": args.model, "api_key_env": args.api_key_env}
        for sample, api in SAMPLES.items():
            prepare(out / sample, sample, api, endpoint)
    print(json.dumps({"pilot": str(out), "samples": list(SAMPLES),
                      "parallel_workers": 2, "prepared_only": args.prepare_only}), flush=True)
    if args.prepare_only:
        return
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {executor.submit(translate, out / sample, sample): sample for sample in SAMPLES}
        for future in as_completed(futures):
            print(json.dumps(future.result()), flush=True)


if __name__ == "__main__":
    main()
