"""One-decision-per-step ReAct controller; does not replace the SDK runner."""
from __future__ import annotations

import json
import re
import time
from typing import Callable

from .tools import WorkspaceTools, clip

ACTIONS = {"list_dir", "read_file", "write_file", "edit_file",
           "run_command", "ask_user", "finish"}
SYSTEM_PROMPT = """You are a Web API → Lean agent. Respond with EXACTLY one JSON object per turn:
{"thought":"Brief rationale based on observed facts","action":"list_dir | read_file | write_file | edit_file | run_command | ask_user | finish","args":{}}
No markdown and no text outside JSON. Do not invent paths, functions, or command results: inspect with list_dir/read_file first.
Keep the task's public inputs unchanged. Do not use sorry, admit, new axioms, or reference proofs.
After writing or editing code, run an appropriate syntax/test command successfully before finish.
Tools: list_dir {path}, read_file {path,start_line,end_line}, write_file {path,content},
edit_file {path,old_text,new_text}, run_command {command}, ask_user {question}, finish {answer}.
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
              wall_seconds: float | None = None) -> dict:
    if max_steps < 1:
        raise ValueError("max_steps must be positive")
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": request}]
    history: list[dict] = []
    edited = False
    checked = False
    deadline = time.monotonic() + wall_seconds if wall_seconds is not None else None
    for step in range(1, max_steps + 1):
        for repair in range(3):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"status": "timed_out", "steps": history, "answer": "Trajectory deadline exceeded."}
                client.timeout = min(client.timeout, remaining)
            raw = client.complete(messages)
            try:
                item = decision(raw)
                break
            except (ValueError, json.JSONDecodeError, TypeError) as error:
                messages.extend([
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": "Invalid decision JSON/schema: "
                     + str(error)[:300] + ". Return exactly one valid JSON decision."},
                ])
                if repair == 2:
                    return {"status": "invalid_decision", "steps": history,
                            "answer": "Model did not return valid JSON after two repairs."}
        action, args = item["action"], item["args"]
        messages.append({"role": "assistant", "content": json.dumps(item, ensure_ascii=False)})
        if action == "finish":
            answer = args.get("answer")
            if not isinstance(answer, str) or not answer.strip():
                observation = {"ok": False, "error": "finish requires a nonempty answer"}
            elif edited and not checked:
                observation = {"ok": False, "error": "Run a successful check after the last edit before finishing"}
            else:
                result = {"status": "completed", "steps": history, "answer": answer}
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": {"ok": True}})
                return result
        else:
            if action == "run_command" and deadline is not None:
                tools.command_timeout = min(tools.command_timeout, max(0.01, deadline - time.monotonic()))
            observation = tools.execute(action, args)
            if observation.get("ok") and action in {"write_file", "edit_file"}:
                edited, checked = True, False
            if action == "run_command" and observation.get("ok"):
                checked = True
        observation = json.loads(json.dumps(observation, ensure_ascii=False))
        note = f"[Observation | step {step}/{max_steps} | action={action}] " + clip(
            json.dumps(observation, ensure_ascii=False))
        messages.append({"role": "user", "content": note})
        history.append({"step": step, "action": action, "ok": observation.get("ok", False)})
        if log:
            log({"step": step, "thought": clip(item["thought"], 200),
                 "action": action, "observation": observation})
    return {"status": "max_steps", "steps": history,
            "answer": "Reached MAX_STEPS without finish; review recorded steps."}
