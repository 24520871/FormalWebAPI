"""Separate ReAct CLI: never substitutes for RQ1's SDK/evaluator protocol."""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

from .agent_loop import run_agent
from .config import load_settings
from .guidance import TASK_GUIDANCE
from .llm_client import ChatClient
from .runner import prepare, write_json
from .skills import NoSkills, StaticSkills
from .tasks import digest
from .tools import WorkspaceTools, clip


def interactive_confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(question).strip().lower() in {"y", "yes"}


def execution_status(result_status: str) -> str:
    # No ReAct finish gate is an independent semantic evaluation, for any task.
    if result_status == "completed":
        return "submitted"
    return result_status


def main(args) -> int:
    if (args.max_steps < 1 or args.max_rounds < 1 or args.max_model_retries < 0
            or not 0 <= args.max_transport_retries <= 5):
        raise ValueError("Steps and rounds must be positive; model retries nonnegative; transport retries 0–5")
    if args.skill_mode == "none" and args.skill:
        raise ValueError("No-skill mode cannot receive --skill")
    settings = load_settings(args.config, allow_model_auto=True)
    key = os.environ.get(settings.endpoint.api_key_env)
    if not key:
        raise ValueError(f"Set {settings.endpoint.api_key_env} before running the agent")
    client = ChatClient(settings.endpoint.base_url,
                        "" if args.model == "auto" or (args.model is None and settings.endpoint.model == "auto")
                        else args.model or settings.endpoint.model,
                         key, max_tokens=settings.budget.max_output_tokens,
                         timeout=settings.budget.wall_seconds,
                         reasoning_effort=args.reasoning_effort
                         if args.reasoning_effort is not None else settings.endpoint.reasoning_effort)
    model = client.resolve_model()
    settings = replace(settings, endpoint=replace(settings.endpoint, model=model),
                       output_dir=args.output_dir or "results/raw_outputs/react")
    provider = StaticSkills(args.skill) if args.skill_mode == "static" else NoSkills()
    run = prepare(args.task, settings, provider)
    task = json.loads((run.workspace / "task.json").read_text(encoding="utf-8"))
    required_outputs = ["Candidate.lean"]
    if task["task_type"] == "T4_patch_generation":
        required_outputs.append("Counterexample.json")
    elif task["task_type"] == "T5_api_evolution":
        required_outputs.append("UpdatedOpenAPI.yaml")
    run.manifest["controller"] = {"name": "react", "version": 6, "max_steps": args.max_steps,
                                    "max_rounds": args.max_rounds,
                                    "max_model_retries": args.max_model_retries,
                                    "max_transport_retries": args.max_transport_retries,
                                    "required_outputs": required_outputs,
                                   "confirm_all_commands": True,
                                   "temperature": client.temperature, "max_tokens": client.max_tokens,
                                   "reasoning_effort": client.reasoning_effort,
                                    "observation_limit": 1100 if task["task_type"] == "T1_formalization" else None,
                                    "context_limit_chars": 6500 if task["task_type"] == "T1_formalization" else None,
                                   "public_finish_check": task["task_type"] == "T1_formalization",
                                   "model": model, "isolation": "none (host shell; not a sandbox)"}
    write_json(run.directory / "manifest.json", run.manifest)
    skills = "\n\n".join((run.directory / skill["snapshot"]).read_text(encoding="utf-8")
                         for skill in run.manifest["skills"])
    request = (args.request or "Hoàn thành task Web API → Lean trong task.json, nộp Candidate.lean.") + \
        "\n\nPublic task:\n" + json.dumps(task, ensure_ascii=False) + \
        ("\n\nApproved skill instructions:\n" + skills if skills else "") + \
        "\n\nTask-specific output contract:\n" + TASK_GUIDANCE.get(task["task_id"], "") + \
        "\n\nOnly the exported workspace is in scope; preserve all provided input files."
    tools = WorkspaceTools(run.workspace, confirm=interactive_confirm,
                           protected=set(run.manifest["input_sha256"]),
                           read_char_limit=850 if task["task_type"] == "T1_formalization" else None,
                           writable_outputs={"Candidate.lean"} if task["task_type"] == "T1_formalization" else None)
    finish_check = None
    if task["task_type"] == "T1_formalization":
        from .public_preflight import check_t1
        finish_check = lambda remaining: check_t1(run.workspace, interactive_confirm, remaining)
    started = time.monotonic()
    with (run.directory / "react-events.jsonl").open("w", encoding="utf-8") as events:
        def log(event: dict) -> None:
            event = json.loads(json.dumps(event, ensure_ascii=False).replace(key, "[REDACTED]"))
            events.write(json.dumps(event, ensure_ascii=False) + "\n")
            events.flush()
            print(f"[Step {event['step']}] Think: {clip(event['thought'], 120)} "
                  f"-> Action: {event['action']} -> Observation: "
                  f"{clip(json.dumps(event['observation'], ensure_ascii=False), 200)}", flush=True)

        try:
            result = run_agent(client, tools, request, max_steps=args.max_steps,
                               log=log, wall_seconds=settings.budget.wall_seconds,
                               max_rounds=args.max_rounds,
                               max_model_retries=args.max_model_retries,
                               max_transport_retries=args.max_transport_retries,
                               required_outputs=tuple(required_outputs),
                               observation_limit=1100 if task["task_type"] == "T1_formalization" else None,
                               finish_check=finish_check,
                               context_limit_chars=6500 if task["task_type"] == "T1_formalization" else None)
        except Exception as error:
            result = {"status": "failed", "steps": [],
                      "answer": f"{type(error).__name__}: {error}".replace(key, "[REDACTED]")}
    modified = [name for name, sha in run.manifest["input_sha256"].items()
                if not (run.workspace / name).is_file()
                or digest((run.workspace / name).read_bytes()) != sha]
    summary = json.loads((run.directory / "summary.json").read_text(encoding="utf-8"))
    summary.update(status=execution_status(result["status"]),
                   controller="react", steps=result["steps"],
                   answer=result["answer"].replace(key, "[REDACTED]"),
                   modified_inputs=modified, wall_seconds=round(time.monotonic() - started, 3),
                   solved=None)
    write_json(run.directory / "summary.json", summary)
    print(json.dumps({"directory": str(run.directory), **summary}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] in {"completed", "submitted"} and not modified else 1
