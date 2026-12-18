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
from .skillnet_adapter import SkillNetConfig, SkillNetRouter, SkillNetSearchConfig, SkillNetSearchRouter
from .skills import NoSkills, SkillNetSkills, StaticSkills
from .tasks import ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Prepare or execute independent agent trajectories")
    run.add_argument("--task", type=Path, required=True)
    run.add_argument("--config", type=Path, default=ROOT / "harness/config.example.yaml")
    run.add_argument("--skill-mode", choices=("none", "static", "skillnet"), default="none")
    run.add_argument("--skill", type=Path, action="append", default=[], help="Fixed skill instruction file; repeatable")
    run.add_argument("--skillnet-method", choices=("search", "route"), default="search",
                     help="search: public catalog, frozen in --skillnet-cache; route: local corpus + index")
    run.add_argument("--skillnet-cache", type=Path, help="Frozen search/download cache (search method)")
    run.add_argument("--skillnet-mode", choices=("keyword", "vector"), default="keyword")
    run.add_argument("--skillnet-corpus", type=Path, help="Frozen skill corpus directory (route method)")
    run.add_argument("--skillnet-index", type=Path, help="Index directory from `skillnet analyze` (skillnet mode)")
    run.add_argument("--skillnet-k", type=int, default=3)
    run.add_argument("--skillnet-backend", choices=("claude", "codex", "dsh"), default=None)
    run.add_argument("--attempts", type=int, default=1)
    run.add_argument("--dry-run", action="store_true", help="Export inputs and prompt, with no SDK/model calls")
    agent = commands.add_parser("agent", help="Experimental JSON ReAct loop (not the SDK benchmark)")
    agent.add_argument("--task", type=Path, required=True)
    agent.add_argument("--config", type=Path, default=ROOT / "harness/config.yaml")
    agent.add_argument("--request", help="User instruction; default: complete the exported task")
    agent.add_argument("--model", help="Explicit model ID or 'auto' (only one model allowed)")
    agent.add_argument("--skill-mode", choices=("none", "static"), default="none")
    agent.add_argument("--skill", type=Path, action="append", default=[])
    agent.add_argument("--max-steps", type=int, default=15)
    agent.add_argument("--max-rounds", type=int, default=1,
                       help="Continue in the same run for this many blocks of max-steps")
    agent.add_argument("--max-model-retries", type=int, default=0,
                       help="Extra attempts per step for empty or invalid model responses")
    agent.add_argument("--max-transport-retries", type=int, default=2,
                       help="Extra model calls per step on connection errors or HTTP 502–504 (default: 2)")
    agent.add_argument("--reasoning-effort", choices=("none", "off", "minimal", "low", "medium", "high", "xhigh", "max"),
                       help="Override endpoint reasoning effort for ReAct; server support varies")
    agent.add_argument("--output-dir", help="Separate artifacts; defaults to results/raw_outputs/react")
    commands.add_parser("doctor", help="Report installed tools; no model calls")
    chat = commands.add_parser("chat", help="Read a streaming LLM response as plain text or one assembled JSON")
    chat.add_argument("--config", type=Path, default=ROOT / "harness/config.yaml")
    chat.add_argument("--prompt", required=True)
    chat.add_argument("--json", action="store_true", help="Print one Chat Completions JSON with assembled message.content")
    chat.add_argument("--max-tokens", type=int, help="Override the output cap for this request")
    chat.add_argument("--reasoning-effort", choices=("none", "off", "minimal", "low", "medium", "high", "xhigh", "max"),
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
        if args.command == "agent":
            from .react import main as run_react
            return run_react(args)
        if args.attempts < 1:
            raise ValueError("--attempts must be positive")
        if args.skill_mode != "static" and args.skill:
            raise ValueError("--skill is only valid with --skill-mode static")
        settings = load_settings(args.config)
        if args.skill_mode == "skillnet":
            root = Path(settings.output_dir) if Path(settings.output_dir).is_absolute() else ROOT / settings.output_dir
            trace = root / "skillnet_routing.jsonl"
            if args.skillnet_method == "search":
                if not args.skillnet_cache:
                    raise ValueError("--skillnet-method search requires --skillnet-cache")
                router = SkillNetSearchRouter(SkillNetSearchConfig(
                    args.skillnet_cache, args.skillnet_k, args.skillnet_mode, trace_path=trace))
            else:
                if not (args.skillnet_corpus and args.skillnet_index):
                    raise ValueError("--skillnet-method route requires --skillnet-corpus and --skillnet-index")
                router = SkillNetRouter(SkillNetConfig(
                    args.skillnet_corpus, args.skillnet_index, args.skillnet_k, args.skillnet_backend, trace))
            provider = SkillNetSkills(router)
        elif args.skill_mode == "static":
            provider = StaticSkills(args.skill)
        else:
            provider = NoSkills()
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
