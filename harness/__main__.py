"""python -m harness: provider-independent DeepSeek Harness entrypoint."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from .config import load_settings
from .runner import DeepSeekRunner, distribution_version, prepare
from .skillnet_adapter import SkillNetConfig, SkillNetRouter, SkillNetSearchConfig, SkillNetSearchRouter
from .skills import NoSkills, SkillNetSkills, StaticSkills
from .tasks import ROOT


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "srcfa":
        from srcfa.cli import main as srcfa_main
        return srcfa_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("srcfa", add_help=False, help="Python-to-Lean SRCFA workflow; use srcfa --help")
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
    agent.add_argument("--output-dir", help="Separate artifacts; defaults to results/raw_outputs/react")
    verify = commands.add_parser("verify", help="SDK ReAct for T1–T5: host LLM, sandbox tools and Lean evaluation")
    tasks = verify.add_mutually_exclusive_group(required=True)
    tasks.add_argument("--task", type=Path)
    tasks.add_argument("--all-tasks", action="store_true", help="Run the five VAmPI seed tasks in independent sessions")
    verify.add_argument("--config", type=Path, default=ROOT / "harness/config.yaml")
    verify.add_argument("--runtime-lock", type=Path, default=ROOT / "sandbox/runtime-lock.json",
                        help="Pinned template/toolchain; two fresh offline sandboxes are created per attempt")
    verify.add_argument("--cpus", type=int, default=2, help="CPU limit per sandbox")
    verify.add_argument("--memory-mib", type=int, default=2048, help="RAM limit per sandbox")
    verify.add_argument("--workspace-mib", type=int, default=256, help="Bounded writable tmpfs per workspace")
    verify.add_argument("--tmp-mib", type=int, default=64, help="Bounded temporary tmpfs per command")
    verify.add_argument("--pids", type=int, default=128, help="PID limit per untrusted command")
    verify.add_argument("--skill-mode", choices=("none", "static"), default="none")
    verify.add_argument("--skill", type=Path, action="append", default=[])
    verify.add_argument("--max-steps", type=int, default=40)
    verify.add_argument("--max-rounds", type=int, default=3)
    verify.add_argument("--max-continuations", type=int, default=2,
                        help="Additional SDK turns if the model stops without an accepted submission")
    verify.add_argument("--check-timeout", type=float, default=60, help="Seconds per tool/evaluator command")
    verify.add_argument("--output-dir", help="Run artifacts; defaults to results/raw_outputs/verification")
    verify.add_argument("--tui", choices=("auto", "on", "off"), default="auto",
                        help="Live dashboard on a TTY; auto/on fall back to progress logs without a terminal")
    cleanup = commands.add_parser("sandbox-cleanup", help="Remove only disposable sandboxes recorded by an interrupted run")
    cleanup.add_argument("--run", required=True, type=Path)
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
        if args.command == "agent":
            from .react import main as run_react
            return run_react(args)
        if args.command == "verify":
            from .verification import main as run_verification
            return run_verification(args)
        if args.command == "sandbox-cleanup":
            from .sandbox_lifecycle import DisposableSandboxes
            managed = DisposableSandboxes.restore(args.run.resolve(strict=True))
            errors = managed.close()
            print(json.dumps({"cleanup_complete": not errors, "errors": errors}, ensure_ascii=False))
            return 1 if errors else 0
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
    except (OSError, ValueError, TypeError, ImportError, RuntimeError) as error:
        parser.exit(2, f"harness: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
