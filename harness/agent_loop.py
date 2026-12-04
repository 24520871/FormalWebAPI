"""One-decision-per-step ReAct controller; does not replace the SDK runner."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Callable

from .llm_client import EmptyContentError, TransientModelError
from .tools import WorkspaceTools, clip

ACTIONS = {"list_dir", "read_file", "write_file", "edit_file",
           "run_command", "ask_user", "finish"}
SYSTEM_PROMPT = """You are a Web API → Lean agent. Respond with EXACTLY one JSON object per turn:
{"thought":"Brief rationale based on observed facts","action":"list_dir | read_file | write_file | edit_file | run_command | ask_user | finish","args":{}}
No markdown and no text outside JSON. Do not invent paths, functions, or command results: inspect with list_dir/read_file first.
All tool paths are relative to the exported workspace: use "task.json" or "."; never use absolute paths or "/workspace".
If read_file returns next_line, continue from that line with start_line; do not reread the same range.
Keep the task's public inputs unchanged. Do not use sorry, admit, new axioms, or reference proofs.
After writing or editing code, run an appropriate syntax/test command successfully before finish.
Tools: list_dir {path}, read_file {path,start_line,end_line}, write_file {path,content},
edit_file {path,old_text,new_text}, run_command {command}, ask_user {question}, finish {answer}.
run_command already starts inside the workspace. Compile with "lake env lean Candidate.lean"; do not cd to /testbed.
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
               max_transport_retries: int = 0,
               required_outputs: tuple[str, ...] = (),
               observation_limit: int | None = None,
               finish_check: Callable[[float | None], tuple[bool, str]] | None = None,
               context_limit_chars: int | None = None) -> dict:
    if max_steps < 1 or max_rounds < 1 or max_model_retries < 0 or max_transport_retries < 0:
        raise ValueError("max_steps and max_rounds must be positive; retries cannot be negative")
    if observation_limit is not None and observation_limit < 100:
        raise ValueError("observation_limit must be at least 100 characters")
    if context_limit_chars is not None and context_limit_chars < 2000:
        raise ValueError("context_limit_chars must be at least 2000 characters")
    total_steps = max_steps * max_rounds
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                 {"role": "user", "content": request}]
    history: list[dict] = []
    observation_indices: list[int] = []
    repeated_action: str | None = None
    repeat_count = 0
    read_counts: Counter[str] = Counter()
    read_cache: dict[str, dict[int, str]] = {}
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
            try:
                for attempt in range(max_transport_retries + 1):
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            return {"status": "timed_out", "steps": history,
                                    "answer": "Trajectory deadline exceeded."}
                        client.timeout = min(client.timeout, remaining)
                    try:
                        raw = client.complete(messages)
                        break
                    except TransientModelError:
                        if attempt == max_transport_retries:
                            raise
                        if log:
                            log({"step": step, "thought": "Transient upstream failure",
                                 "action": "model_retry",
                                 "observation": {"ok": False, "attempt": attempt + 1,
                                                 "error": "Connection/HTTP 502–504; retrying model request"}})
                        delay = min(2 ** attempt, 4)
                        if deadline is not None:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                return {"status": "timed_out", "steps": history,
                                        "answer": "Trajectory deadline exceeded."}
                            delay = min(delay, remaining)
                        time.sleep(delay)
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
                diagnostic = getattr(client, "last_completion", {})
                if log:
                    log({"step": step, "thought": "Invalid model action (content withheld)",
                         "action": "invalid_model_output",
                         "observation": {"ok": False, "error_type": type(error).__name__,
                                         "raw_chars": len(raw),
                                         "finish_reason": diagnostic.get("finish_reason"),
                                          "prompt_tokens": diagnostic.get("prompt_tokens"),
                                          "completion_tokens": diagnostic.get("completion_tokens")}})
                if (diagnostic.get("finish_reason") == "length"
                        and isinstance(diagnostic.get("prompt_tokens"), int)
                        and diagnostic["prompt_tokens"] >= 3800
                        and isinstance(diagnostic.get("completion_tokens"), int)
                        and diagnostic["completion_tokens"] <= 128):
                    return {"status": "context_exhausted", "steps": history,
                            "answer": "Upstream truncated action at its effective context limit; "
                                      "increase server context or reduce prompt/history. "
                                      "Increasing client max_output_tokens alone will not help."}
                messages.extend([
                    {"role": "assistant", "content": clip(raw, 2000)},
                    {"role": "user", "content": "Invalid decision JSON/schema: "
                     + str(error)[:300] + ". Return exactly one short valid JSON decision."},
                ])
                if repair == 2 + max_model_retries:
                    return {"status": "invalid_decision", "steps": history,
                            "answer": f"Model did not return valid JSON after {repair} repairs."}
        action, args = item["action"], item["args"]
        messages.append({"role": "assistant", "content": json.dumps(item, ensure_ascii=False)})
        if action in {"read_file", "list_dir"}:
            signature = json.dumps([action, args], sort_keys=True, ensure_ascii=False)
            repeat_count = repeat_count + 1 if signature == repeated_action else 1
            repeated_action = signature
        else:
            repeated_action, repeat_count = None, 0
        if repeat_count >= 3:
            observation = {"ok": False, "error":
                           "Repeated identical read/list action three times. "
                           "Use a workspace-relative path or continue from next_line; "
                           "stopping to avoid a loop."}
            history.append({"step": step, "action": action, "ok": False})
            if log:
                log({"step": step, "thought": clip(item["thought"], 200),
                     "action": action, "observation": observation})
            return {"status": "stalled", "steps": history, "answer": observation["error"]}
        if action == "read_file" and context_limit_chars is not None:
            # A model can loop over three ranges without repeating any single
            # action consecutively; don't pay for the same source indefinitely.
            signature = json.dumps(args, sort_keys=True, ensure_ascii=False)
            read_counts[signature] += 1
            if read_counts[signature] >= 3:
                observation = {"ok": False, "error":
                               "Already read this exact file range twice. Stop rereading and "
                               "write Candidate.lean from the source inspected so far."}
                history.append({"step": step, "action": action, "ok": False})
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": observation})
                return {"status": "stalled", "steps": history, "answer": observation["error"]}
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
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return {"status": "timed_out", "steps": history,
                            "answer": "Trajectory deadline exceeded."}
                if finish_check is not None:
                    ok, detail = finish_check(remaining)
                    observation = {"ok": ok, "error": detail} if not ok else {"ok": True}
                else:
                    observation = {"ok": True}
                if observation["ok"]:
                    result = {"status": "completed", "steps": history, "answer": answer}
                    if log:
                        log({"step": step, "thought": clip(item["thought"], 200),
                             "action": action, "observation": observation})
                    return result
        else:
            if action == "run_command" and deadline is not None:
                tools.command_timeout = min(tools.command_timeout, max(0.01, deadline - time.monotonic()))
            observation = tools.execute(action, args)
            if (context_limit_chars is not None and action == "read_file"
                    and observation.get("ok") and isinstance(args.get("path"), str)):
                path = args["path"]
                start = args.get("start_line", 1)
                if type(start) is int:
                    read_cache.setdefault(path, {})[start] = observation.get("content", "")
            if not observation.get("ok") and observation.get("error") == "path must stay inside the workspace":
                observation["error"] += '; use "task.json" or "." relative to workspace, never /workspace or an absolute path'
            if observation.get("ok") and action in {"write_file", "edit_file"}:
                edited, checked = True, False
            if action == "run_command" and observation.get("ok"):
                checked = True
        observation = json.loads(json.dumps(observation, ensure_ascii=False))
        note = f"[Observation | step {step}/{total_steps} | action={action}] " + clip(
            json.dumps(observation, ensure_ascii=False), observation_limit or 5000)
        if observation_limit is not None:
            # Keep an actionable recent observation; older raw file dumps stay
            # in react-events.jsonl, not in the request sent back to the model.
            for index in observation_indices:
                prior = messages[index]["content"]
                messages[index]["content"] = clip(prior, 180)
        messages.append({"role": "user", "content": note})
        observation_indices.append(len(messages) - 1)
        history.append({"step": step, "action": action, "ok": observation.get("ok", False)})
        if (context_limit_chars is not None
                and sum(len(m["content"]) for m in messages) > context_limit_chars):
            # Keep public source excerpts, not old action JSON (which may contain
            # the entire Candidate.lean). Full observations remain in the log.
            inspected = []
            for path, chunks in read_cache.items():
                if path.endswith(("handler.py", "spec.yaml")):
                    excerpt = "\n".join(chunks[n] for n in sorted(chunks))
                    inspected.append(f"{path}:\n{clip(excerpt, 2300 if path.endswith('handler.py') else 1100)}")
            progress = (f"Previous steps: {len(history)}; Candidate.lean "
                        f"{'exists' if (tools.root / 'Candidate.lean').is_file() else 'not written'}; "
                        "continue in the same workspace. Do not reread inspected ranges. "
                        "Use write_file/edit_file for Candidate.lean, then compile; never use sorry.\n"
                        + "\n".join(inspected))
            messages = messages[:2] + [{"role": "user", "content": clip(progress, 3800)},
                                       {"role": "user", "content": clip(note, 500)}]
            observation_indices = [len(messages) - 1]
        if log:
            log({"step": step, "thought": clip(item["thought"], 200),
                 "action": action, "observation": observation})
    return {"status": "max_steps", "steps": history,
            "answer": f"Reached {total_steps} total steps without finish; review recorded steps."}
