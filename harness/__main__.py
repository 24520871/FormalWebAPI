"""python -m harness: provider-independent DeepSeek Harness entrypoint."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

from .config import load_settings
from .runner import DeepSeekRunner, distribution_version, prepare
from .skills import NoSkills, StaticSkills
from .tasks import ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Prepare or execute independent agent trajectories")
    run.add_argument("--task", type=Path, required=True)
    run.add_argument("--config", type=Path, default=ROOT / "harness/config.example.yaml")
    run.add_argument("--skill-mode", choices=("none", "static", "skillnet"), default="none")
    run.add_argument("--skill", type=Path, action="append", default=[], help="Fixed skill instruction file; repeatable")
    run.add_argument("--attempts", type=int, default=1)
    run.add_argument("--dry-run", action="store_true", help="Export inputs and prompt, with no SDK/model calls")
    commands.add_parser("doctor", help="Report installed tools; no model calls")
    chat = commands.add_parser("chat", help="Read a streaming LLM response as plain text or one assembled JSON")
    chat.add_argument("--config", type=Path, default=ROOT / "harness/config.yaml")
    chat.add_argument("--prompt", required=True)
    chat.add_argument("--json", action="store_true", help="Print one Chat Completions JSON with assembled message.content")
    chat.add_argument("--max-tokens", type=int, help="Override the output cap for this request")
    chat.add_argument("--reasoning-effort", choices=("none", "minimal", "low", "medium", "high", "xhigh", "max"),
                      help="Override the configured reasoning effort for this request")
    aggregate = commands.add_parser("aggregate", help="Summarize execution status, not scientific solve rates")
    aggregate.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            print(json.dumps({"sdk": distribution_version("deepseek-harness-sdk"),
                              "runtime": distribution_version("deepseek-harness-runtime-bin"),
                              "pyyaml": importlib.util.find_spec("yaml") is not None,
                              "lake": shutil.which("lake")}, indent=2))
            return 0
        if args.command == "aggregate":
            if not args.directory.is_dir():
                raise ValueError(f"Run directory does not exist: {args.directory}")
            rows = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(args.directory.glob("run-*/summary.json"))]
            groups = {}
            for row in rows:
                key = (row["model"], row["skill_mode"], row["task_type"])
                groups.setdefault(key, []).append(row)
            report = [{"model": key[0], "skill_mode": key[1], "task_type": key[2],
                       "trajectories": len(group), "execution_status": dict(Counter(row["status"] for row in group)),
                       "solved": None} for key, group in sorted(groups.items())]
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "chat":
            from .chat import chat_completion
            settings = load_settings(args.config)
            if args.max_tokens is not None:
                settings = replace(settings, budget=replace(settings.budget, max_output_tokens=args.max_tokens))
            if args.reasoning_effort is not None:
                settings = replace(settings, endpoint=replace(settings.endpoint, reasoning_effort=args.reasoning_effort))
            emit = None if args.json else lambda text: print(text, end="", flush=True)
            result = chat_completion(settings, args.prompt, emit)
            if args.json:
                key = os.environ.get(settings.endpoint.api_key_env, "")
                output = json.dumps(result, ensure_ascii=False, indent=2)
                print(output.replace(key, "[REDACTED]") if key else output)
            else:
                choice = result["choices"][0]
                if choice["finish_reason"] == "length":
                    raise ValueError("LLM reached max_tokens before completing its answer; increase --max-tokens or reduce --reasoning-effort")
                if not choice["message"]["content"]:
                    raise ValueError("LLM returned no answer content; use --json to inspect reasoning, tool calls and finish_reason")
                print()
            return 0
        if args.attempts < 1:
            raise ValueError("--attempts must be positive")
        if args.skill_mode == "skillnet":
            raise ValueError("SkillNet routing is an adapter interface for now; supply a real SkillNetSkills router through the Python API")
        if args.skill_mode == "none" and args.skill:
            raise ValueError("No-skill mode cannot receive --skill")
        settings = load_settings(args.config)
        provider = StaticSkills(args.skill) if args.skill_mode == "static" else NoSkills()
        failed = False
        for _ in range(args.attempts):
            prepared = prepare(args.task, settings, provider)
            summary = json.loads((prepared.directory / "summary.json").read_text()) if args.dry_run else DeepSeekRunner().run(prepared, settings)
            print(json.dumps({"directory": str(prepared.directory), **summary}, ensure_ascii=False, indent=2))
            failed |= summary["status"] not in {"prepared", "completed"}
        return 1 if failed else 0
    except (OSError, ValueError, TypeError, ImportError) as error:
        parser.exit(2, f"harness: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
