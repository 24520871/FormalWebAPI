"""One-decision-per-step ReAct controller; does not replace the SDK runner."""
from __future__ import annotations

import json
import re
import time
from typing import Callable

from .llm_client import EmptyContentError
from .tools import WorkspaceTools, clip

ACTIONS = {"list_dir", "read_file", "write_file", "edit_file",
           "run_command", "check", "ask_user", "finish"}
SYSTEM_PROMPT = """You are a Web API → Lean agent. Respond with EXACTLY one JSON object per turn:
{"thought":"Brief rationale based on observed facts","action":"list_dir | read_file | write_file | edit_file | run_command | check | ask_user | finish","args":{}}
No markdown and no text outside JSON. Do not invent paths, functions, or command results: inspect with list_dir/read_file first.
Keep the task's public inputs unchanged. Do not use sorry, admit, new axioms, or reference proofs.
After writing or editing Candidate.lean, call check {} and fix every error before finish.
Tools: list_dir {path}, read_file {path,start_line,end_line}, write_file {path,content},
edit_file {path,old_text,new_text}, check {} (builds the inputs and compiles Candidate.lean; needs no approval), run_command {command}, ask_user {question}, finish {answer}.
Write answers and questions in the user's language. If an action fails, inspect the observation and recover.
Do not claim proof success merely because an agent run ended; independent evaluation determines correctness."""


def decision(text: str) -> dict:
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n?```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    value = json.loads(text)
    if (not isinstance(value, dict) or set(value) != {"thought", "action", "args"}
            or not isinstance(value["thought"], str)
            or value["action"] not in ACTIONS or not isinstance(value["args"], dict)):
        raise ValueError("Expected {thought: string, action: supported action, args: object}")
    return value


def run_agent(client, tools: WorkspaceTools, request: str, *, max_steps: int = 15,
               log: Callable[[dict], None] | None = None,
               wall_seconds: float | None = None, max_rounds: int = 1,
               max_model_retries: int = 0,
               required_outputs: tuple[str, ...] = ()) -> dict:
    if max_steps < 1 or max_rounds < 1 or max_model_retries < 0:
        raise ValueError("max_steps and max_rounds must be positive; retries cannot be negative")
    total_steps = max_steps * max_rounds
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                 {"role": "user", "content": request}]
    history: list[dict] = []
    edited = False
    checked = False
    deadline = time.monotonic() + wall_seconds if wall_seconds is not None else None
    for step in range(1, total_steps + 1):
        if step > 1 and (step - 1) % max_steps == 0:
            messages.append({"role": "user", "content":
                             "Continue this same task in the existing workspace. "
                             "Inspect work already done and finish a checked Candidate.lean; "
                             "do not start over."})
        for repair in range(3 + max_model_retries):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"status": "timed_out", "steps": history, "answer": "Trajectory deadline exceeded."}
                client.timeout = min(client.timeout, remaining)
            try:
                raw = client.complete(messages)
            except EmptyContentError as error:
                messages.append({"role": "user", "content":
                                 f"{error}. Respond with one short JSON action, "
                                 "with no markdown or reasoning outside the JSON."})
                if repair == 2 + max_model_retries:
                    return {"status": "empty_response", "steps": history, "answer": str(error)}
                continue
            except RuntimeError as error:
                # Authentication, context overflow and transport errors need
                # intervention; repeating the same request can loop forever.
                return {"status": "failed", "steps": history, "answer": str(error)}
            try:
                item = decision(raw)
                break
            except (ValueError, json.JSONDecodeError, TypeError) as error:
                messages.extend([
                    {"role": "assistant", "content": clip(raw, 2000)},
                    {"role": "user", "content": "Invalid decision JSON/schema: "
                     + str(error)[:300] + ". Return exactly one short valid JSON decision."},
                ])
                if repair == 2 + max_model_retries:
                    return {"status": "invalid_decision", "steps": history,
                            "answer": f"Model did not return valid JSON after {repair} repairs. Last error: {str(error)[:300]}. Meta: {getattr(client, 'last_meta', None)}. Last raw output ({len(raw)} chars): {clip(raw, 1500)}"}
        action, args = item["action"], item["args"]
        messages.append({"role": "assistant", "content": json.dumps(item, ensure_ascii=False)})
        if action == "finish":
            answer = args.get("answer")
            missing = [name for name in required_outputs
                       if not (tools.root / name).is_file()
                       or (tools.root / name).is_symlink()
                       or (tools.root / name).stat().st_size == 0]
            if not isinstance(answer, str) or not answer.strip():
                observation = {"ok": False, "error": "finish requires a nonempty answer"}
            elif missing:
                observation = {"ok": False, "error": "Cannot finish: write required output files "
                               + ", ".join(missing) + " in the workspace, then check them."}
            elif edited and not checked:
                observation = {"ok": False, "error": "Run a successful check after the last edit before finishing"}
            else:
                result = {"status": "completed", "steps": history, "answer": answer}
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": {"ok": True}})
                return result
        else:
            if action in {"run_command", "check"} and deadline is not None:
                tools.command_timeout = min(tools.command_timeout, max(0.01, deadline - time.monotonic()))
            observation = tools.execute(action, args)
            if observation.get("ok") and action in {"write_file", "edit_file"}:
                edited, checked = True, False
            if action in {"run_command", "check"} and observation.get("ok"):
                checked = True
        observation = json.loads(json.dumps(observation, ensure_ascii=False))
        note = f"[Observation | step {step}/{total_steps} | action={action}] " + clip(
            json.dumps(observation, ensure_ascii=False))
        messages.append({"role": "user", "content": note})
        history.append({"step": step, "action": action, "ok": observation.get("ok", False)})
        if log:
            log({"step": step, "thought": clip(item["thought"], 200),
                 "action": action, "observation": observation})
    return {"status": "max_steps", "steps": history,
            "answer": f"Reached {total_steps} total steps without finish; review recorded steps."}
