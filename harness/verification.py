"""SDK-backed ReAct controller on the host; tools and Lean run through sbx."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import time
from dataclasses import replace

from .config import load_settings
from .diagnostics import runtime_failure
from .evaluate import TASK_GUIDANCE, TASKS, evaluate_run
from .runner import DeepSeekRunner, prepare, write_json
from .sandbox_executor import SandboxEvaluator, SandboxTools, SandboxTransport
from .sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock
from .skills import NoSkills, StaticSkills
from .tasks import digest
from .progress import ProgressWriter, emit, sdk_events
from .tui import RunUI
from .native_bridge import NativeToolBridge, NativeBudgetExceeded, PLUGIN_PATH, SCHEMA_PATH


NATIVE_SYSTEM_PROMPT = """You are a Web API formal-verification agent using Lean 4.15.
Use the provided native tools to inspect public inputs, write files, run Lean, and submit.
Start by listing the workspace and reading task.json and its input source files.
A code block or a promise in your response does not create a file: use write_file/edit_file.
All tool paths are relative to the isolated workspace. Inputs and toolchain are read-only.
Preserve the fixed model, theorem statement, names and interfaces unless the task requests a patch.
Do not use sorry, admit, new axioms, reference proofs, or invented command results.
Use Lean diagnostics to repair actual files. Call submit to request independent evaluation.
If submit returns rejection diagnostics, repair the outputs and submit again in this session.
Only the evaluator can accept a submission. needs_review still requires human semantic review.
You may give short natural-language updates alongside tool calls; do not emit JSON action envelopes.
"""


def configure_runtime(directory: Path) -> None:
    """Keep native SDK dispatch, replacing host tools with the private guest bridge."""
    import yaml
    path = directory / "runtime.patch.yaml"
    patch = yaml.safe_load(path.read_text())
    patch.extend({"id": name, "disabled": True} for name in (
        "persistent-bash", "persistent-pwsh", "tool-fs", "tool-working-directory",
        "session-checkpoint-policy"))
    patch.append({"id": "system-prompt", "config": {
        "includeHarnessIdentity": False, "includeRuntimeContext": False,
        "personaPrefix": NATIVE_SYSTEM_PROMPT}})
    patch.append({"insert": [{"id": "formalwebapi-native-tools", "name": str(PLUGIN_PATH), "config": {
        "schemaPath": str(SCHEMA_PATH), "socketPathEnv": "FWA_TOOL_BRIDGE_SOCKET"}}]})
    path.write_text(yaml.safe_dump(patch), encoding="utf-8")


def run_worker(directory: Path) -> int:
    manifest = json.loads((directory / "manifest.json").read_text())
    key = os.environ[manifest["settings"]["endpoint"]["api_key_env"]]
    with ProgressWriter(directory, secrets=(key,)):
        try:
            return _run_worker(directory)
        except BaseException as error:
            emit("error", error=f"{type(error).__name__}: {error}")
            raise


def _run_worker(directory: Path) -> int:
    from deepseek_harness import DeepSeekHarness
    manifest = json.loads((directory / "manifest.json").read_text())
    opts, endpoint = manifest["controller"], manifest["settings"]["endpoint"]
    budget = {**manifest["settings"]["budget"], "wall_seconds": opts["execution_wall_seconds"]}
    key = os.environ[endpoint["api_key_env"]]
    redact = lambda text: text.replace(key, "[REDACTED]")
    workspace = directory / "workspace"
    deadline = time.monotonic() + budget["wall_seconds"]
    limits = SandboxLimits(**opts["limits"])
    tools = SandboxTools(workspace, SandboxTransport(opts["sandbox"], lock=opts["runtime_lock"], limits=limits),
                         protected=set(manifest["input_sha256"]), command_timeout=opts["check_timeout"])
    if opts["sandbox"] == opts["evaluation_sandbox"]:
        raise ValueError("Agent and evaluator must use different disposable sandboxes")
    manifest["sandbox_workspace"] = tools.remote
    write_json(directory / "manifest.json", manifest)
    evaluator = SandboxEvaluator(SandboxTransport(opts["evaluation_sandbox"], lock=opts["runtime_lock"], limits=limits))
    task = json.loads((workspace / "task.json").read_text())
    skill_text = "\n\n".join((directory / s["snapshot"]).read_text() for s in manifest["skills"])
    prompt = ("Complete this public Web API formal-verification task using the native tools. "
              "Inspect the actual files first, write Candidate.lean and all required outputs, "
              "run Lean, and call submit. Use submit diagnostics to repair rejected work.\n\n"
              + json.dumps(task, ensure_ascii=False) + "\n\n" + TASK_GUIDANCE.get(task["task_id"], "")
              + ("\n\nApproved skill instructions:\n" + skill_text if skill_text else ""))
    max_steps = opts["max_steps"] * opts["max_rounds"]
    failures, event_count = {}, 0

    def check():
        emit("evaluator_start")
        report = evaluate_run(directory, timeout=min(opts["check_timeout"], max(0.01, deadline-time.monotonic())), executor=evaluator)
        report["execution"] = {"backend": "sbx", "sandbox": opts["evaluation_sandbox"], "separate_sandbox": True}
        report = json.loads(redact(json.dumps(report, ensure_ascii=False)))
        emit("evaluation_result", status=report["status"], solved=report.get("solved"))
        write_json(directory / "independent-evaluation.json", report)
        with (directory / "evaluation-history.jsonl").open("a") as stream:
            stream.write(json.dumps(report, ensure_ascii=False) + "\n")
        return report

    status, answer = "missing_submission", "No accepted submission was produced."
    with (directory / "events.jsonl").open("w") as events, NativeToolBridge(
        tools, required_outputs=tuple(opts["required_outputs"]), evaluate=check,
        max_calls=max_steps, deadline=deadline, secret=key,
    ) as bridge:
        def observe(notification):
            nonlocal event_count
            event_count += 1
            failures.update(runtime_failure(notification.payload))
            events.write(redact(json.dumps({"method": notification.method, "payload": notification.payload})) + "\n")
            events.flush()
            for update in sdk_events(notification.payload):
                emit(**update)
            event = notification.payload.get("event", {})
            if event.get("type") == "step/start":
                bridge.steps += 1
                if bridge.accepted is None and (bridge.steps > max_steps or bridge.exhausted or time.monotonic() >= deadline):
                    raise NativeBudgetExceeded("Native model/tool/deadline budget exhausted")
                emit("llm_request", step=bridge.steps, total_steps=max_steps, retry=0)

        try:
            with DeepSeekHarness(
                dsh_home=str(directory / "dsh-home"), cwd=str(workspace), runtime_cwd=str(workspace),
                profile="sdk-minimal", provider="webapi-model", model=endpoint["model"],
                max_tokens=budget["max_output_tokens"], reasoning_effort=endpoint.get("reasoning_effort"),
                patches=(str(directory / "runtime.patch.yaml"),),
                env={"FWA_TOOL_BRIDGE_SOCKET": str(bridge.socket_path)},
                initialize_timeout_seconds=min(30.0, max(0.01, deadline-time.monotonic())),
            ) as harness:
                session = harness.start_session(manifest["session_id"])
                for continuation in range(opts["max_continuations"] + 1):
                    result = session.run([{"type": "text", "text": prompt}], on_notification=observe)
                    answer = redact(result.final_response)
                    (directory / "response.md").write_text(answer, encoding="utf-8")
                    (directory / f"response-{continuation}.md").write_text(answer, encoding="utf-8")
                    if bridge.accepted is not None:
                        status = "completed"
                        break
                    if bridge.submissions and bridge.submissions[-1]["status"] == "infrastructure_error":
                        status = "infrastructure_error"
                        break
                    if result.finish_reason != "completed":
                        status, answer = "failed", "SDK turn ended: " + str(result.finish_reason)
                        break
                    if bridge.steps >= max_steps or bridge.exhausted:
                        status = "max_steps"
                        break
                    prompt = ("Your turn ended without an accepted file submission. Use list_dir/read_file to inspect "
                              "the workspace, write or repair the required outputs using native tools, and call submit. "
                              "A final response alone does not create or submit files.")
                    if continuation < opts["max_continuations"]:
                        emit("retry", error="SDK turn ended without an accepted submit; continuing the same session")
        except NativeBudgetExceeded as error:
            status, answer = "max_steps", str(error)
        if bridge.submissions and bridge.submissions[-1]["status"] == "infrastructure_error":
            status = "infrastructure_error"
        tools.sync()
        summary = {"status": status, "answer": answer, "controller": "react-sdk-native",
                   "event_count": event_count, "steps": bridge.calls, "model_steps": bridge.steps,
                   "evaluated_submissions": len(bridge.submissions),
                   "has_submission": (workspace / "Candidate.lean").is_file(),
                   **({"runtime_error": failures} if failures else {})}
        emit("worker_end", status=status)
        write_json(directory / "worker-result.json", json.loads(redact(json.dumps(summary, ensure_ascii=False))))
    return 0


def main(args) -> int:
    ui = RunUI(getattr(args, "tui", "auto"))
    fullscreen = ui.fullscreen
    try:
        with ui:
            return _main(args, ui)
    finally:
        if fullscreen:
            for row in ui.results:
                print(json.dumps(row, ensure_ascii=False), flush=True)


def execute_attempt(prepared, settings, lock, limits, attempt_started, ui, task_index=1, task_count=1):
    key = os.environ[settings.endpoint.api_key_env]
    with ProgressWriter(prepared.directory, secrets=(key,)):
        ui.attach(prepared.directory)
        emit("task_start", task=prepared.manifest["task_id"], model=settings.endpoint.model,
             task_index=task_index, task_count=task_count,
             budget=settings.budget.wall_seconds,
             total_steps=prepared.manifest["controller"]["max_steps"] * prepared.manifest["controller"]["max_rounds"])
        try:
            with DisposableSandboxes(prepared.directory, lock=lock, limits=limits) as managed:
                prepared.manifest["controller"].update(
                    sandbox=managed.names["agent"], evaluation_sandbox=managed.names["eval"],
                    sandbox_metadata=managed.state["sandboxes"],
                    execution_wall_seconds=max(0.01, settings.budget.wall_seconds - (time.monotonic() - attempt_started)))
                write_json(prepared.directory / "manifest.json", prepared.manifest)
                summary = DeepSeekRunner().run(prepared, settings)
            evaluation_path = prepared.directory / "independent-evaluation.json"
            evaluation = json.loads(evaluation_path.read_text()) if evaluation_path.exists() else {}
            emit("task_end", execution_status=summary["status"], evaluation_status=evaluation.get("status", "not_evaluated"))
            return summary, evaluation
        except BaseException as error:
            emit("error", error=f"{type(error).__name__}: {error}")
            raise


def _main(args, ui) -> int:
    if args.max_steps < 1 or args.max_rounds < 1 or getattr(args, "max_continuations", 2) < 0:
        raise ValueError("Steps and rounds must be positive; continuations cannot be negative")
    if not math.isfinite(args.check_timeout) or args.check_timeout <= 0:
        raise ValueError("check-timeout must be finite and positive")
    if args.skill_mode == "none" and args.skill:
        raise ValueError("--skill requires --skill-mode static")
    settings = load_settings(args.config)
    if not os.environ.get(settings.endpoint.api_key_env):
        raise ValueError(f"Set {settings.endpoint.api_key_env} on the host before starting")
    settings = replace(settings, output_dir=args.output_dir or "results/raw_outputs/verification")
    lock = runtime_lock(args.runtime_lock)
    limits = SandboxLimits(cpus=args.cpus, memory_mib=args.memory_mib, workspace_mib=args.workspace_mib,
                           tmp_mib=args.tmp_mib, pids=args.pids)
    tasks = sorted(TASKS.values()) if args.all_tasks else [args.task]
    provider = StaticSkills(args.skill) if args.skill_mode == "static" else NoSkills()
    rows = []
    for task_index, task_path in enumerate(tasks, 1):
        attempt_started = time.monotonic()
        prepared = prepare(task_path, settings, provider)
        task_type = prepared.manifest["task_type"]
        outputs = ["Candidate.lean"]
        outputs += {"T4_patch_generation": ["Counterexample.json"],
                    "T5_api_evolution": ["UpdatedOpenAPI.yaml"]}.get(task_type, [])
        configure_runtime(prepared.directory)
        prepared.manifest["patch_sha256"] = digest((prepared.directory / "runtime.patch.yaml").read_bytes())
        from dataclasses import asdict
        prepared.manifest["controller"] = {
            "name": "react-sdk-native", "version": 3, "protocol": "native_tool_calls", "runtime_lock": lock, "limits": asdict(limits),
            "max_steps": args.max_steps, "max_rounds": args.max_rounds,
            "max_continuations": getattr(args, "max_continuations", 2), "check_timeout": args.check_timeout,
            "required_outputs": outputs, "host_model_tools": False,
            "native_plugin_sha256": digest(PLUGIN_PATH.read_bytes()), "native_schema_sha256": digest(SCHEMA_PATH.read_bytes()),
        }
        write_json(prepared.directory / "manifest.json", prepared.manifest)
        if not ui.defer_json:
            print(json.dumps({"directory": str(prepared.directory), "task": prepared.manifest["task_id"],
                              "status": "starting"}), flush=True)
        summary, evaluation = execute_attempt(prepared, settings, lock, limits, attempt_started, ui, task_index, len(tasks))
        row = {"directory": str(prepared.directory), "task": prepared.manifest["task_id"],
               "execution_status": summary["status"], "evaluation_status": evaluation.get("status", "not_evaluated"),
               "solved": evaluation.get("solved") if summary["status"] == "completed" else None}
        rows.append(row)
        ui.results.append(row)
        if not ui.defer_json:
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return 0 if all(r["execution_status"] == "completed" and r["evaluation_status"] in {
        "verified", "needs_review"} for r in rows) else 1
