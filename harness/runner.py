"""Prepare reproducible trajectories and supervise the SDK subprocess."""
from __future__ import annotations

import datetime as dt
import importlib.metadata
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from .interfaces import PreparedRun, SDK_VERSION, Settings, SkillProvider, settings_dict
from .tasks import ROOT, digest, export_inputs, load_task, task_prompt


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def distribution_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def prepare(task_path: Path, settings: Settings, skills: SkillProvider) -> PreparedRun:
    task, base = load_task(task_path)
    selected = [asdict(skill) for skill in skills.select(task)]
    session = "run-" + uuid.uuid4().hex
    root = Path(settings.output_dir)
    if not root.is_absolute():
        root = ROOT / root
    directory = root.resolve() / session
    workspace = directory / "workspace"
    workspace.mkdir(parents=True, exist_ok=False)
    hashes = export_inputs(task, base, workspace)
    write_json(workspace / "task.json", task)
    hashes["task.json"] = digest((workspace / "task.json").read_bytes())
    prompt = task_prompt(task, selected)
    (directory / "prompt.md").write_text(prompt, encoding="utf-8")
    skill_manifest = []
    for index, skill in enumerate(selected):
        relative = f"skills/{index:03d}.md"
        path = directory / relative
        path.parent.mkdir(exist_ok=True)
        path.write_text(skill["content"], encoding="utf-8")
        skill_manifest.append({"name": skill["name"], "source": skill["source"],
                               "snapshot": relative, "sha256": digest(path.read_bytes())})
    model = {"id": settings.endpoint.model, "contextWindow": settings.endpoint.context_window}
    if settings.endpoint.reasoning_effort is not None:
        effort = settings.endpoint.reasoning_effort
        model["reasoningEfforts"] = {effort: effort}
    patch = [
        {"id": "sandbox-policy", "config": {"mode": "workspace-write", "workspaceRoot": str(workspace)}},
        # The native DeepSeek route speaks Messages, not OpenAI Chat Completions.
        # Mount the official multi-provider adapter rather than rewriting requests.
        {"id": "llm-deepseek", "disabled": True},
        {"insert": [{"id": "llm-pi-ai", "name": "@deepseek-ai/dsh-llm-pi-ai", "config": {
            "providers": {"webapi-model": {
                "api": "openai-completions", "baseURL": settings.endpoint.base_url,
                "apiKeyEnv": settings.endpoint.api_key_env,
                "defaultContextWindow": settings.endpoint.context_window,
                "models": [model],
                "retryPolicy": {"mode": "normal", "maxRetries": 0},
            }}}}]},
        # Keep auxiliary model work out of this initial interface experiment.
        {"id": "compaction-basic", "disabled": True},
        {"id": "session-title", "disabled": True},
        {"id": "llm-retry", "disabled": True},
    ]
    import yaml
    (directory / "runtime.patch.yaml").write_text(yaml.safe_dump(patch), encoding="utf-8")
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True)
    manifest = {
        "schema_version": 1, "run_id": session, "session_id": session,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "task_id": task["task_id"], "task_type": task["task_type"],
        "settings": settings_dict(settings), "skill_mode": skills.mode,
        "skills": skill_manifest, "skill_routing": getattr(skills, "trace", None),
        "input_sha256": hashes,
        "task_sha256": digest((workspace / "task.json").read_bytes()),
        "prompt_sha256": digest(prompt.encode("utf-8")),
        "patch_sha256": digest((directory / "runtime.patch.yaml").read_bytes()),
        "git_commit": revision.stdout.strip() if revision.returncode == 0 else None,
        "git_dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None,
        "harness": {"name": "deepseek-harness-sdk", "required_version": SDK_VERSION,
                    "installed_version": distribution_version("deepseek-harness-sdk"),
                    "runtime_version": distribution_version("deepseek-harness-runtime-bin"),
                    "profile": "sdk-minimal", "provider_route": "webapi-model",
                    "protocol": "openai-completions"},
    }
    write_json(directory / "manifest.json", manifest)
    write_json(directory / "summary.json", {
        "run_id": session, "task_id": task["task_id"], "task_type": task["task_type"],
        "model": settings.endpoint.model, "skill_mode": skills.mode,
        "status": "prepared", "solved": None,
    })
    return PreparedRun(directory, workspace, session, manifest)


def kill_process_group(process: subprocess.Popen) -> None:
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        process.kill()


class DeepSeekRunner:
    """The runtime owns its native tool/repair loop; parent enforces wall time."""

    def run(self, prepared: PreparedRun, settings: Settings) -> dict:
        if settings_dict(settings) != prepared.manifest["settings"]:
            raise ValueError("Execution settings must match the prepared manifest")
        summary_path = prepared.directory / "summary.json"
        summary = json.loads(summary_path.read_text())
        if summary["status"] != "prepared":
            raise ValueError("A trajectory can only be executed once; prepare a fresh run")
        key = os.environ.get(settings.endpoint.api_key_env)
        if not key:
            summary.update(status="failed", error=f"Set environment variable {settings.endpoint.api_key_env}")
            write_json(summary_path, summary)
            return summary
        if any(distribution_version(name) != SDK_VERSION
               for name in ("deepseek-harness-sdk", "deepseek-harness-runtime-bin")):
            summary.update(status="failed", error="Install the pinned harness/requirements.txt in this Python environment")
            write_json(summary_path, summary)
            return summary
        started = time.monotonic()
        summary.update(status="running")
        write_json(summary_path, summary)
        # Never place the credential in argv, manifests, or worker request files.
        process = None
        try:
            with (prepared.directory / "worker.log").open("w", encoding="utf-8") as log:
                worker_env = os.environ.copy()
                attempt_timeout = settings.endpoint.connect_attempt_timeout_ms
                if attempt_timeout is not None:
                    # The bundled Node runtime inherits this through the worker.
                    # Preserve other Node options while applying the endpoint's timeout.
                    option = f"--network-family-autoselection-attempt-timeout={attempt_timeout}"
                    worker_env["NODE_OPTIONS"] = (worker_env.get("NODE_OPTIONS", "") + " " + option).strip()
                process = subprocess.Popen(
                    [sys.executable, "-m", "harness.worker", str(prepared.directory)],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=(os.name == "posix"),
                    env=worker_env,
                )
                controller = prepared.manifest.get("controller", {})
                wall_limit = min(settings.budget.wall_seconds,
                                 controller.get("execution_wall_seconds", settings.budget.wall_seconds))
                process.wait(timeout=max(0.01, wall_limit))
            result_file = prepared.directory / "worker-result.json"
            if process.returncode != 0 or not result_file.is_file():
                summary.update(status="failed", error="SDK worker failed; inspect worker.log")
            else:
                result = json.loads(result_file.read_text(encoding="utf-8"))
                summary.update(result)
        except subprocess.TimeoutExpired:
            kill_process_group(process)
            process.wait()
            summary.update(status="timed_out", error="Trajectory wall-clock budget exhausted")
        except KeyboardInterrupt:
            if process is not None:
                kill_process_group(process)
                process.wait()
            summary.update(status="interrupted")
            raise
        except (OSError, ValueError) as error:
            summary.update(status="failed", error=str(error).replace(key, "[REDACTED]"))
        finally:
            summary["wall_seconds"] = round(time.monotonic() - started, 3)
            # The agent can edit staged files; make changes visible to future evaluators.
            summary["modified_inputs"] = [
                name for name, sha in prepared.manifest["input_sha256"].items()
                if not (prepared.workspace / name).is_file()
                or digest((prepared.workspace / name).read_bytes()) != sha
            ]
            summary["solved"] = None  # An execution is not an independent task evaluation.
            write_json(summary_path, summary)
            log_path = prepared.directory / "worker.log"
            if log_path.is_file():
                log_path.write_text(log_path.read_text(encoding="utf-8").replace(key, "[REDACTED]"), encoding="utf-8")
        return summary
