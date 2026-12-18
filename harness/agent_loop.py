"""One-decision-per-step ReAct controller; does not replace the SDK runner."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Callable

from .llm_client import EmptyContentError, TransientModelError
from .safety import workspace_path
from .tools import WorkspaceTools, clip, forbidden_lean_construct

ACTIONS = {"list_dir", "read_file", "write_file", "edit_file",
           "run_command", "check_candidate", "check", "ask_user", "finish"}
LEAN_ERROR_LINE = re.compile(r"^.+?:\d+:\d+: error:|^error:", re.I)
SYSTEM_PROMPT = """You are a Web API → Lean agent. Respond with EXACTLY one JSON object per turn:
{"thought":"Brief rationale based on observed facts","action":"list_dir | read_file | write_file | edit_file | run_command | check_candidate | check | ask_user | finish","args":{}}
No markdown and no text outside JSON. Do not invent paths, functions, or command results: inspect with list_dir/read_file first.
All tool paths are relative to the exported workspace: use "task.json" or "."; never use absolute paths or "/workspace".
If read_file returns next_line, continue from that line with start_line; do not reread the same range.
Keep the task's public inputs unchanged. Do not use sorry, admit, new axioms, or reference proofs.
After writing or editing Candidate.lean, compile and fix every error before finish.
Tools: list_dir {path}, read_file {path,start_line,end_line}, write_file {path,content},
edit_file {path,old_text,new_text}, run_command {command}, check_candidate {}, ask_user {question}, finish {answer}.
run_command already starts inside the workspace. Compile with "lake env lean Candidate.lean"; do not cd to /testbed.
For non-T1 tasks, check {} builds inputs and compiles Candidate.lean after user approval.
Write answers and questions in the user's language. If an action fails, inspect the observation and recover.
Do not claim proof success merely because an agent run ended; independent evaluation determines correctness."""


def decision(text: str, *, allow_lean: bool = False,
             lean_fence_only: bool = False, lean_json_compat: bool = False) -> dict:
    text = text.strip()
    if lean_fence_only and not allow_lean:
        raise ValueError("Lean-only submissions require allow_lean")
    if allow_lean:
        lean = re.fullmatch(r"```lean[ \t]*\n(.*?)\n```", text, re.S | re.I)
        if lean and lean.group(1).strip() and len(lean.group(1)) <= 40000:
            return {"thought": "Write complete Candidate.lean",
                    "action": "write_file",
                    "args": {"path": "Candidate.lean", "content": lean.group(1) + "\n"}}
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n?```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    value = json.loads(text)
    if (not isinstance(value, dict) or set(value) != {"thought", "action", "args"}
            or not isinstance(value["thought"], str)
            or value["action"] not in ACTIONS or not isinstance(value["args"], dict)):
        raise ValueError("Expected {thought: string, action: supported action, args: object}")
    if lean_fence_only and not lean_json_compat and value["action"] in {"write_file", "edit_file"}:
        raise ValueError("T1 code must be one standalone ```lean fenced block, not JSON")
    return value


def decision_metadata(text: str) -> dict:
    """Schema hints only; never log raw model content, thoughts, args or key values."""
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n?```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        # Parser-owned message and offset, never the offending model text.
        return {"json_shape": "not_plain_object",
                "json_error": error.msg, "error_offset": error.pos}
    except (ValueError, TypeError):
        return {"json_shape": "not_plain_object"}
    if not isinstance(value, dict):
        return {"json_shape": type(value).__name__}
    return {
        "json_shape": "object",
        "has_thought": isinstance(value.get("thought"), str),
        "has_args_object": isinstance(value.get("args"), dict),
        "action_known": value.get("action") in ACTIONS
        if isinstance(value.get("action"), str) else False,
        "has_extra_keys": bool(set(value) - {"thought", "action", "args"}),
        "missing_keys": sorted({"thought", "action", "args"} - set(value)),
    }


def read_summary(cache: dict[str, dict[int, str]]) -> str:
    """Describe previously returned public ranges without reading files again."""
    ranges = []
    for path, chunks in cache.items():
        parts = []
        for start, content in sorted(chunks.items()):
            count = len(content.splitlines())
            if count:
                parts.append(f"{start}-{start + count - 1}")
        if parts:
            ranges.append(f"{path}: lines {', '.join(parts)}")
    return "; ".join(ranges) or "No successful file reads recorded."


def first_compiler_error(output: str) -> dict:
    """Summarize Lean diagnostics for the model; keep the original in the event log."""
    lines = output.splitlines()
    errors = [i for i, line in enumerate(lines) if LEAN_ERROR_LINE.match(line)]
    start = errors[0] if errors else 0
    stop = errors[1] if len(errors) > 1 else len(lines)
    excerpt = "\n".join(lines[start:min(stop, start + 7)])
    return {"first_error": clip(excerpt, 1100),
            "additional_errors": max(0, len(errors) - 1),
            "full_diagnostics": "react-events.jsonl"}


def model_compile_observation(observation: dict) -> dict:
    """Send only the first diagnostic; never truncate the persisted observation."""
    summary = json.loads(json.dumps(observation, ensure_ascii=False))
    for result in (summary, summary.get("compile", {})):
        if result.get("exit_code") not in (None, 0):
            text = result.get("stdout", "") or result.get("stderr", "")
        elif result.get("previous_exit_code") not in (None, 0):
            text = result.get("previous_stdout", "")
        else:
            continue
        if text:
            result.update(first_compiler_error(text))
            result.pop("stdout", None)
            result.pop("stderr", None)
            result.pop("previous_stdout", None)
    return summary


def completion_metadata(client, request_index: int) -> dict:
    """Allowlist-only request metadata; never record a prompt or private reasoning."""
    diagnostic = getattr(client, "last_completion", None)
    metadata = {
        "request_index": request_index,
        "requested_model": getattr(client, "model", None),
        "reasoning_effort": getattr(client, "reasoning_effort", None),
        "max_tokens": getattr(client, "max_tokens", None),
        "model_reported": None, "finish_reason": None,
        "prompt_tokens": None, "completion_tokens": None,
        "reasoning_chars": None,
    }
    if isinstance(diagnostic, dict):
        for name in ("model_reported", "finish_reason", "prompt_tokens",
                     "completion_tokens", "reasoning_chars"):
            value = diagnostic.get(name)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                metadata[name] = value
    return metadata


def run_agent(client, tools: WorkspaceTools, request: str, *, max_steps: int = 15,
               log: Callable[[dict], None] | None = None,
               wall_seconds: float | None = None, max_rounds: int = 1,
               max_model_retries: int = 0,
               max_transport_retries: int = 0,
               required_outputs: tuple[str, ...] = (),
               observation_limit: int | None = None,
                finish_check: Callable[[float | None], tuple[bool, str]] | None = None,
                context_limit_chars: int | None = None,
                  allow_lean_response: bool = False,
                  lean_fence_only: bool = False,
                  lean_json_compat: bool = False,
                  auto_check_candidate: bool = False) -> dict:
    if max_steps < 1 or max_rounds < 1 or max_model_retries < 0 or max_transport_retries < 0:
        raise ValueError("max_steps and max_rounds must be positive; retries cannot be negative")
    if observation_limit is not None and observation_limit < 100:
        raise ValueError("observation_limit must be at least 100 characters")
    if context_limit_chars is not None and context_limit_chars < 2000:
        raise ValueError("context_limit_chars must be at least 2000 characters")
    total_steps = max_steps * max_rounds
    system_prompt = SYSTEM_PROMPT
    if lean_fence_only and not allow_lean_response:
        raise ValueError("Lean fence-only mode requires Lean responses")
    if lean_json_compat and not lean_fence_only:
        raise ValueError("Lean JSON compatibility requires Lean fence mode")
    if auto_check_candidate and (not allow_lean_response
                                 or required_outputs != ("Candidate.lean",)
                                 or not tools.candidate_check):
        raise ValueError("Automatic candidate checks require T1 Candidate.lean tooling")
    if allow_lean_response:
        if required_outputs != ("Candidate.lean",):
            raise ValueError("Lean fence responses require only Candidate.lean as output")
        if lean_fence_only:
            system_prompt = system_prompt.replace(
                "Respond with EXACTLY one JSON object per turn:",
                "For non-code tool actions respond with EXACTLY one JSON object:")
            system_prompt = system_prompt.replace(
                "No markdown and no text outside JSON.",
                "For JSON actions, no markdown or text outside JSON; code submissions use the Lean fence below.")
            system_prompt = system_prompt.replace(
                "write_file {path,content},\nedit_file {path,old_text,new_text},",
                "write_file/edit_file: only via standalone Lean fence (T1),")
            system_prompt += ("\nT1 CODE PROTOCOL: To write or revise Candidate.lean, "
                              "return ONLY the COMPLETE Lean source inside one standalone "
                              "```lean fenced block. No JSON, preface or trailing explanation. "
                              + ("JSON write_file/edit_file for Candidate.lean are accepted as a "
                                 "compatibility fallback, but prefer the Lean fence. "
                                 if lean_json_compat else
                                 "JSON write_file and edit_file are NOT accepted. ") +
                              "For read_file, check_candidate and finish, return one JSON action. ")
        else:
            system_prompt += ("\nFor T1 only: when writing the COMPLETE Candidate.lean, you may "
                              "instead respond with exactly one ```lean fenced code block, "
                              "with no JSON or text outside it. For all other actions use "
                              "the JSON schema above. Do not emit incomplete code. ")
        system_prompt += ("Each response must contain a complete Lean file, not a truncated fragment. "
                          + ("After every successful Candidate.lean write or edit, the controller "
                             "automatically asks permission to compile that exact file and returns "
                             "the result in the same observation. Do not request another check "
                             "for unchanged source; repair compiler errors by submitting the "
                             "complete revised file. "
                             if auto_check_candidate else
                             "After writing, use check_candidate with empty args {} to compile "
                             "Candidate.lean. ")
                          + "Do not inspect Lean installation or propose shell commands.")
        if auto_check_candidate:
            system_prompt += (
                "\nT1 DEVELOPMENT ORDER (one Candidate.lean, no extra files): "
                "first implement real Lean.Json parsing and serialization preserving "
                "the entire supplied users list; then implement request-body validation "
                "before authentication; then token-subject authorization and persistent "
                "email update. Introduce only real, compiling helpers, revising the "
                "whole file at each checkpoint. Each draft is compiled automatically, "
                "but a partial draft is NOT a final answer: do not finish until all "
                "branches and state changes match the source and public behavior checks pass. "
                "Never use placeholder helpers, fixed response JSON or sorry.")
    messages = [{"role": "system", "content": system_prompt},
                 {"role": "user", "content": request}]
    history: list[dict] = []
    observation_indices: list[int] = []
    repeated_action: str | None = None
    repeat_count = 0
    read_counts: Counter[str] = Counter()
    read_cache: dict[str, dict[int, str]] = {}
    repeated_read_warnings = 0
    writes_without_check = 0
    blocked_write_warnings = 0
    repeated_failed_write_warnings = 0
    duplicate_check_warnings = 0
    unchanged_write_warnings = 0
    forbidden_write_warnings = 0
    edited = False
    checked = False
    request_index = 0
    if log is not None:
        event_sink = log

        def log(event: dict) -> None:
            if event["action"] != "model_retry":
                event = {**event, "completion": completion_metadata(client, request_index)}
            event_sink(event)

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
                        request_index += 1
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
                if log:
                    log({"step": step, "thought": "Model returned no actionable content",
                         "action": "model_empty_response",
                         "observation": {"ok": False, "error_type": type(error).__name__}})
                messages.append({"role": "user", "content":
                                 f"{error}. Respond with one short JSON action, "
                                 "with no markdown or reasoning outside the JSON."})
                if repair == 2 + max_model_retries:
                    return {"status": "empty_response", "steps": history, "answer": str(error)}
                continue
            except RuntimeError as error:
                # Authentication, context overflow and transport errors need
                # intervention; repeating the same request can loop forever.
                if log:
                    log({"step": step, "thought": "Model request failed",
                         "action": "model_request_failed",
                         "observation": {"ok": False, "error_type": type(error).__name__}})
                return {"status": "failed", "steps": history, "answer": str(error)}
            try:
                item = decision(raw, allow_lean=allow_lean_response,
                                lean_fence_only=lean_fence_only,
                                lean_json_compat=lean_json_compat)
                break
            except (ValueError, json.JSONDecodeError, TypeError) as error:
                diagnostic = getattr(client, "last_completion", {})
                if log:
                    log({"step": step, "thought": "Invalid model action (content withheld)",
                         "action": "invalid_model_output",
                         "observation": {"ok": False, "error_type": type(error).__name__,
                                         "raw_chars": len(raw),
                                         "schema": decision_metadata(raw),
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
                # Do not put large malformed replies (potentially a whole Lean
                # file) back into the context. They are not valid tool calls.
                repair_hint = (
                    "For ANY Candidate.lean write or repair return ONLY a complete standalone "
                    "```lean fenced block. For other actions return one valid JSON object."
                    if lean_fence_only else
                    "For a complete Candidate.lean, return ONLY a ```lean fenced code block; "
                    "otherwise return ONE valid JSON object with thought, action and args."
                    if allow_lean_response else
                    "Return one JSON object with exactly the top-level keys thought, action, args.")
                if lean_json_compat:
                    repair_hint += (" Valid JSON write_file/edit_file actions for Candidate.lean "
                                    "are also accepted if you cannot emit a Lean fence.")
                messages.append({"role": "user", "content":
                                 "Invalid decision JSON/schema: " + str(error)[:200]
                                 + ". " + repair_hint})
                if repair == 2 + max_model_retries:
                    return {"status": "invalid_decision", "steps": history,
                            "answer": f"Model did not return valid JSON after {repair} repairs. Last error: {str(error)[:300]}. Meta: {getattr(client, 'last_meta', None)}. Last raw output ({len(raw)} chars): {clip(raw, 1500)}"}
        action, args = item["action"], item["args"]
        # Never teach the next turn to stuff Lean source into escaped JSON.
        assistant_index = len(messages)
        messages.append({"role": "assistant", "content":
                         raw.strip() if lean_fence_only and raw.strip().lower().startswith("```lean")
                         else ("Candidate.lean code submission (checking workspace result)"
                               if lean_json_compat and action in {"write_file", "edit_file"} else
                               json.dumps(item, ensure_ascii=False))})
        if action in {"read_file", "list_dir"}:
            signature = json.dumps([action, args], sort_keys=True, ensure_ascii=False)
            repeat_count = repeat_count + 1 if signature == repeated_action else 1
            repeated_action = signature
        else:
            repeated_action, repeat_count = None, 0
        if repeat_count >= 3 and (context_limit_chars is None or action != "read_file"):
            observation = {"ok": False, "error":
                           "Repeated identical read/list action three times. "
                           "Use a workspace-relative path or continue from next_line; "
                           "stopping to avoid a loop."}
            history.append({"step": step, "action": action, "ok": False})
            if log:
                log({"step": step, "thought": clip(item["thought"], 200),
                     "action": action, "observation": observation})
            return {"status": "stalled", "steps": history, "answer": observation["error"]}
        blocked_read = False
        blocked_write = False
        path = args.get("path")
        is_output_read = False
        if isinstance(path, str):
            try:
                is_output_read = (workspace_path(tools.root, path)
                                  .relative_to(tools.root).as_posix() in required_outputs)
            except ValueError:
                pass
        if action == "read_file" and context_limit_chars is not None and not is_output_read:
            # A model can loop over three ranges without repeating any single
            # action consecutively; don't pay for the same source indefinitely.
            signature = json.dumps(args, sort_keys=True, ensure_ascii=False)
            read_counts[signature] += 1
            if read_counts[signature] >= 3:
                repeated_read_warnings += 1
                summary = read_summary(read_cache)
                if repeated_read_warnings > 2:
                    error = ("Still rereading previously inspected source after two warnings. "
                             "Stopping to avoid an unbounded loop.")
                    observation = {"ok": False, "error": error, "read_summary": summary}
                    history.append({"step": step, "action": action, "ok": False})
                    if log:
                        log({"step": step, "thought": clip(item["thought"], 200),
                             "action": action, "observation": observation})
                    return {"status": "stalled", "steps": history, "answer": error}
                blocked_read = True
                has_candidate = (tools.root / "Candidate.lean").is_file()
                observation = {
                    "ok": False,
                    "error": "This range was already read. No file was reopened.",
                    "read_summary": summary,
                    "next_action": (("Use check_candidate with args {} now; " if allow_lean_response
                                     else "Run lake env lean Candidate.lean now; ")
                                    + "fix compiler errors, do not reread public inputs."
                                    if has_candidate else
                                    "Write Candidate.lean now using the inspected source "
                                    "and public task contract; do not reread it."),
                }
        if (action in {"write_file", "edit_file"}
                and (auto_check_candidate or
                     (context_limit_chars is not None and writes_without_check >= 2))):
            blocked_write = True
            if allow_lean_response and tools.candidate_check:
                write_result = tools.execute(action, args)
                if write_result.get("ok"):
                    edited, checked = True, False
                    unchanged_write_warnings = 0
                    forbidden_write_warnings = 0
                    if deadline is not None:
                        tools.command_timeout = min(tools.command_timeout,
                                                    max(0.01, deadline - time.monotonic()))
                    # The proposed write is now on disk. check_candidate reads
                    # that exact file, never the preceding draft.
                    compile_result = tools.execute("check_candidate", {})
                    observation = {**write_result, "ok": bool(compile_result.get("ok")),
                                   "compile": compile_result}
                    if "exit_code" in compile_result:
                        writes_without_check = 0
                        blocked_write_warnings = 0
                        checked = bool(compile_result["ok"])
                        duplicate_check_warnings = 0
                    else:
                        if "previous_exit_code" in compile_result:
                            # A cached compiler failure is not an approval refusal.
                            blocked_write_warnings = 0
                        else:
                            writes_without_check += 1
                            blocked_write_warnings += 1
                else:
                    observation = write_result
                    if "previous_exit_code" in write_result:
                        blocked_write_warnings = 0
            else:
                blocked_write_warnings += 1
                observation = {"ok": False, "error":
                               "Two edits since the last check. Run lake env lean "
                               "Candidate.lean before editing again."}
            if blocked_write_warnings > 2:
                history.append({"step": step, "action": action, "ok": False})
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": observation})
                return {"status": "stalled", "steps": history,
                        "answer": "Repeated edits without an approved compilation; stopped."}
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
            elif (allow_lean_response
                  and (forbidden := forbidden_lean_construct(
                      (tools.root / "Candidate.lean").read_text(encoding="utf-8")))):
                observation = {"ok": False, "error": f"T1 forbids {forbidden} in Candidate.lean"}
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
        elif not blocked_read and not blocked_write:
            if action in {"run_command", "check_candidate", "check"} and deadline is not None:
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
                writes_without_check += 1
                unchanged_write_warnings = 0
                forbidden_write_warnings = 0
            if (action in {"write_file", "edit_file"} and allow_lean_response
                    and observation.get("error") in {
                        "Candidate.lean is identical to the current file; make a substantive edit",
                        "edit_file would not change Candidate.lean",
                    }):
                unchanged_write_warnings += 1
                if unchanged_write_warnings >= 3:
                    history.append({"step": step, "action": action, "ok": False})
                    if log:
                        log({"step": step, "thought": clip(item["thought"], 200),
                             "action": action, "observation": observation})
                    return {"status": "stalled", "steps": history,
                            "answer": "Model repeatedly submitted identical Candidate.lean; "
                                      "stopped without overwriting the file."}
            is_t1_compile = (action == "check_candidate" or
                             (allow_lean_response and action == "run_command" and
                              args.get("command") == "lake env lean Candidate.lean"))
            if action in {"run_command", "check_candidate", "check"} and "exit_code" in observation:
                # Refusal is not a check. Failed compilation still gives
                # actionable feedback and permits another edit.
                if is_t1_compile or not allow_lean_response:
                    writes_without_check = 0
                    blocked_write_warnings = 0
                if observation.get("ok") and (is_t1_compile or not allow_lean_response):
                    checked = True
                if is_t1_compile:
                    duplicate_check_warnings = 0
            if is_t1_compile and "previous_exit_code" in observation:
                duplicate_check_warnings += 1
                if duplicate_check_warnings >= 3:
                    history.append({"step": step, "action": action, "ok": False})
                    if log:
                        log({"step": step, "thought": clip(item["thought"], 200),
                             "action": action, "observation": observation})
                    return {"status": "stalled", "steps": history,
                            "answer": "Repeated compilation requests for unchanged Candidate.lean; "
                                      "edit the file before checking again."}
        if (blocked_write and allow_lean_response
                and observation.get("error") in {
                    "Candidate.lean is identical to the current file; make a substantive edit",
                    "edit_file would not change Candidate.lean",
                }):
            unchanged_write_warnings += 1
            if unchanged_write_warnings >= 3:
                history.append({"step": step, "action": action, "ok": False})
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": observation})
                return {"status": "stalled", "steps": history,
                        "answer": "Model repeatedly submitted identical Candidate.lean; "
                                  "stopped without overwriting the file."}
        if (allow_lean_response and action in {"write_file", "edit_file"}
                and observation.get("error", "").startswith("T1 forbids ")):
            forbidden_write_warnings += 1
            if forbidden_write_warnings >= 3:
                history.append({"step": step, "action": action, "ok": False})
                if log:
                    log({"step": step, "thought": clip(item["thought"], 200),
                         "action": action, "observation": observation})
                return {"status": "stalled", "steps": history,
                        "answer": "Model repeatedly submitted forbidden sorry/admit/axiom; "
                                  "no invalid Candidate.lean was written."}
        observation = json.loads(json.dumps(observation, ensure_ascii=False))
        if action in {"write_file", "edit_file"} and allow_lean_response:
            cached_failure = ("previous_exit_code" in observation or
                              "previous_exit_code" in observation.get("compile", {}))
            if cached_failure:
                repeated_failed_write_warnings += 1
                if repeated_failed_write_warnings >= 3:
                    history.append({"step": step, "action": action, "ok": False})
                    if log:
                        log({"step": step, "thought": clip(item["thought"], 200),
                             "action": action, "observation": observation})
                    return {"status": "stalled", "steps": history,
                            "answer": "Model repeatedly submitted a previously failing "
                                      "Candidate.lean; fix the cached Lean errors before resubmitting."}
            elif ("exit_code" in observation.get("compile", {})
                  or observation.get("ok")):
                repeated_failed_write_warnings = 0
        if lean_json_compat and action in {"write_file", "edit_file"} and observation.get("ok"):
            candidate = tools.root / "Candidate.lean"
            if candidate.is_file() and not candidate.is_symlink():
                # Do not echo a JSON-escaped source into the model's next context.
                messages[assistant_index]["content"] = (
                    "```lean\n" + candidate.read_text(encoding="utf-8").rstrip("\n") + "\n```")
        if (allow_lean_response and action in {"run_command", "check_candidate"}
                and observation.get("exit_code") not in (None, 0)):
            observation["repair_hint"] = (
                "Compiler failed. Replace the COMPLETE Candidate.lean (one handle definition), "
                "fix the first error before downstream errors, use actual Lean 4.15 Lean.Json "
                "functions and types; no imaginary helpers, stubs or sorry. "
                "Use one standalone ```lean block containing the whole corrected file.")
        if (auto_check_candidate and action in {"write_file", "edit_file"}
                and observation.get("compile", {}).get("exit_code") not in (None, 0)):
            observation["repair_hint"] = (
                "The file was written, but automatic Lean compilation failed. "
                "Use the compiler errors below to replace the COMPLETE Candidate.lean; "
                "do not repeat the same source. Submit one standalone ```lean block.")
        # A truncated read is not a paginated file read: it causes the agent
        # to mistake the UI's omitted middle for missing file contents.
        if context_limit_chars is not None and observation_limit is not None:
            note_limit = (max(observation_limit, 6000)
                          if action == "read_file" and observation.get("ok")
                          else max(observation_limit, 3000)
                          if "compile" in observation else observation_limit)
        else:
            note_limit = observation_limit or 5000
        repair_prefix = observation.get("repair_hint", "")
        model_observation = (model_compile_observation(observation)
                             if allow_lean_response else observation)
        note = (f"[Observation | step {step}/{total_steps} | action={action}] "
                + (repair_prefix + "\n" if repair_prefix else "")
                + clip(json.dumps(model_observation, ensure_ascii=False), note_limit))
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
            # the entire Candidate.lean). The T1 request already contains its
            # exported handler and OpenAPI; never replace those with a tiny
            # tail of the latest read.
            inspected = []
            if "source_code (" not in request:
                for path, chunks in read_cache.items():
                    if path.endswith(("handler.py", "spec.yaml")):
                        excerpt = "\n".join(chunks[n] for n in sorted(chunks))
                        inspected.append(f"{path}:\n{clip(excerpt, 3000 if path.endswith('handler.py') else 600)}")
            candidate = tools.root / "Candidate.lean"
            draft = ""
            if candidate.is_file() and not candidate.is_symlink():
                draft = "\nCurrent Candidate.lean (full if under 6000 chars):\n" + clip(
                    candidate.read_text(encoding="utf-8"), 6000)
            compile_hint = ("use the first compiler error in the last observation; "
                            "submit a substantively revised complete file, not another "
                            "check of the same content. "
                            if auto_check_candidate else
                            "compile it with check_candidate {}" if allow_lean_response else
                            "compile it with lake env lean Candidate.lean")
            progress = (f"Previous steps: {len(history)}; Candidate.lean "
                        f"{'exists' if candidate.is_file() else 'not written'}; "
                        "continue in the same workspace. Do not reread inspected ranges. "
                        f"If Candidate.lean exists, {compile_hint} "
                        "before rewriting. Fix errors; never use sorry or placeholders.\n"
                        + "\n".join(inspected) + draft)
            messages = messages[:2] + [{"role": "user", "content": clip(progress, 8000)},
                                       {"role": "user", "content":
                                        clip(note, 3500 if "compile" in observation else 500)}]
            observation_indices = [len(messages) - 1]
        if log:
            log({"step": step, "thought": clip(item["thought"], 200),
                 "action": action, "observation": observation})
    return {"status": "max_steps", "steps": history,
            "answer": f"Reached {total_steps} total steps without finish; review recorded steps."}
