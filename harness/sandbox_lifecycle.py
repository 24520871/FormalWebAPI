"""Own exactly two disposable sbx instances per attempt, including failure cleanup."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import subprocess
import time

from .runner import write_json
from .tasks import ROOT
from .progress import emit


@dataclass(frozen=True)
class SandboxLimits:
    cpus: int = 2
    memory_mib: int = 2048
    workspace_mib: int = 256
    tmp_mib: int = 64
    pids: int = 128
    file_mib: int = 8

    def __post_init__(self):
        for name, value in asdict(self).items():
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if self.memory_mib < 512 or self.workspace_mib + self.tmp_mib >= self.memory_mib - 128:
            raise ValueError("Memory must leave room for Lean outside the bounded tmpfs mounts")
        if self.pids < 16:
            raise ValueError("pids must be at least 16")


def runtime_lock(path: Path = ROOT / "sandbox/runtime-lock.json") -> dict:
    lock = json.loads(path.read_text(encoding="utf-8"))
    if lock.get("schema_version") != 1 or not re.fullmatch(r"sha256:[0-9a-f]{64}", lock.get("template", "")):
        raise ValueError("Sandbox template must be pinned to a sha256 image ID")
    if lock["lean_toolchain"] != (ROOT / "lean-toolchain").read_text().strip():
        raise ValueError("Sandbox toolchain lock differs from repository lean-toolchain")
    if not re.fullmatch(r"/home/agent/\.elan/toolchains/[A-Za-z0-9_.-]+", lock.get("lean_directory", "")):
        raise ValueError("Invalid locked Lean directory")
    return lock


class DisposableSandboxes:
    @classmethod
    def restore(cls, directory: Path):
        saved = json.loads((directory / "sandbox-lifecycle.json").read_text())
        lock = {**runtime_lock(), "template": saved["template"]}
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", lock["template"]):
            raise ValueError("Invalid saved image ID")
        instance = cls(directory, lock=lock, limits=SandboxLimits(**saved["limits"]))
        if saved.get("run_id") != directory.name or not set(saved.get("sandboxes", {})) <= set(instance.names):
            raise ValueError("Invalid lifecycle ownership record")
        for role, item in saved["sandboxes"].items():
            if item.get("name") != instance.names[role]:
                raise ValueError("Saved sandbox name is not owned by this run")
        instance.state = saved
        return instance

    def __init__(self, directory: Path, *, lock: dict, limits: SandboxLimits):
        self.directory, self.lock, self.limits = directory, lock, limits
        token = directory.name.removeprefix("run-")
        if not re.fullmatch(r"[0-9a-f]{32}", token):
            raise ValueError("Managed sandbox lifecycle requires a generated run UUID")
        self.names = {role: f"fwa-{token}-{role}" for role in ("agent", "eval")}
        self.state = {"schema_version": 1, "run_id": directory.name,
                      "template": lock["template"], "limits": asdict(limits), "sandboxes": {},
                      "cleanup_complete": False}

    def save(self):
        write_json(self.directory / "sandbox-lifecycle.json", self.state)

    def __enter__(self):
        try:
            for role, name in self.names.items():
                self.state["sandboxes"][role] = {"name": name, "state": "creating"}
                emit("sandbox_status", role=role, name=name, state="creating")
                self.save()
                result = subprocess.run([
                    "sbx", "--no-input", "create", "--name", name,
                    "--template", self.lock["template"], "--pull", "never",
                    "--deny-network", "**", "--cpus", str(self.limits.cpus),
                    "--memory", f"{self.limits.memory_mib}m", "--skills", "off",
                    "--static-mcp", "none", "shell",
                ], capture_output=True, text=True, timeout=90)
                if result.returncode:
                    raise RuntimeError(f"Cannot create {role} sandbox: " + result.stderr[-2000:])
                from .sandbox_executor import SandboxTransport
                metadata = SandboxTransport(name, lock=self.lock, limits=self.limits).preflight()
                self.state["sandboxes"][role].update(state="ready", **metadata)
                emit("sandbox_status", role=role, name=name, state="ready")
                self.save()
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        errors = []
        for role, item in reversed(list(self.state["sandboxes"].items())):
            if item["state"] == "removed":
                continue
            name = item["name"]
            emit("sandbox_status", role=role, name=name, state="removing")
            try:
                inspected = subprocess.run(["sbx", "--no-input", "inspect", name, "--format", "json"],
                                           capture_output=True, text=True, timeout=15)
                if inspected.returncode:
                    if any(word in inspected.stderr.lower() for word in ("not found", "does not exist", "no such sandbox")):
                        item["state"] = "removed"
                        emit("sandbox_status", role=role, name=name, state="removed")
                        continue
                    raise RuntimeError(inspected.stderr[-1000:])
                state = json.loads(inspected.stdout)
                if item.get("id") and state.get("id") != item["id"]:
                    raise RuntimeError("Sandbox identity changed; refusing to remove an unowned instance")
                # Names are random, private to this run, and recorded before creation.
                result = subprocess.run(["sbx", "--no-input", "rm", "--force", name],
                                        capture_output=True, text=True, timeout=75)
                if result.returncode:
                    raise RuntimeError(result.stderr[-1000:])
                item["state"] = "removed"
                emit("sandbox_status", role=role, name=name, state="removed")
                item["removed_at_unix"] = time.time()
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                item["cleanup_error"] = str(error)
                emit("sandbox_status", role=role, name=name, state="cleanup_failed")
                emit("error", error=str(error))
                errors.append(f"{role}: {error}")
            finally:
                self.save()
        self.state["cleanup_complete"] = not errors
        self.save()
        return errors

    def __exit__(self, exc_type, exc, tb):
        errors = self.close()
        if errors and exc_type is None:
            raise RuntimeError("Sandbox cleanup failed; see sandbox-lifecycle.json: " + "; ".join(errors))
        return False
