"""Host-side sbx transport. Agent text is sent only to the guest's fixed RPC helper."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import subprocess
import uuid
from dataclasses import asdict

from .safety import workspace_path
from .tools import clip
from .sandbox_lifecycle import SandboxLimits, runtime_lock

HELPER = Path(__file__).with_name("sandbox_worker.py").read_text(encoding="utf-8")


def encode_files(root: Path) -> dict:
    result, total = {}, 0
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError("refusing to upload symlink")
        if p.is_file() and p.suffix != ".log" and not any(part in {".lake", ".git", "__pycache__"} for part in p.relative_to(root).parts):
            total += p.stat().st_size
            if total > 16 * 1024 * 1024:
                raise ValueError("Workspace upload exceeds 16 MiB")
            result[p.relative_to(root).as_posix()] = base64.b64encode(p.read_bytes()).decode()
            if len(result) > 2048:
                raise ValueError("Too many workspace files")
    return result


class SandboxTransport:
    def __init__(self, sandbox: str, *, lock: dict | None = None, limits: SandboxLimits | None = None):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", sandbox):
            raise ValueError("invalid sandbox name")
        self.sandbox = sandbox
        self.lock, self.limits = lock or runtime_lock(), limits or SandboxLimits()

    def preflight(self) -> dict:
        proc = subprocess.run(["sbx", "--no-input", "inspect", self.sandbox, "--format", "json"],
                              capture_output=True, text=True, timeout=30)
        if proc.returncode:
            raise RuntimeError("Cannot inspect sandbox: " + proc.stderr[-2000:])
        state = json.loads(proc.stdout)
        if state.get("host_mounts") or state.get("runtime_mounts") or state.get("workspace"):
            raise ValueError("Use a sandbox without host mounts; export only the task inputs")
        if state.get("image_digest") != self.lock["template"]:
            raise ValueError("Sandbox image differs from the pinned runtime lock")
        if state.get("mcp_servers") or state.get("mcp_mode") != "static":
            raise ValueError("Sandbox must have static MCP set to none")
        policy = subprocess.run(["sbx", "--no-input", "policy", "ls", self.sandbox, "--json"],
                                capture_output=True, text=True, timeout=30)
        if policy.returncode:
            raise RuntimeError("Cannot verify sandbox network policy: " + policy.stderr[-1000:])
        rules = json.loads(policy.stdout).get("rules", [])
        denied = set()
        for rule in rules:
            if (rule.get("decision") == "deny" and rule.get("status") == "active"
                    and rule.get("scope") == "sandbox:" + self.sandbox and "**" in rule.get("resources", [])):
                denied.update(rule.get("actions", []))
        if not {"net:connect:tcp", "net:connect:udp"} <= denied:
            raise ValueError("Sandbox must explicitly deny all TCP and UDP outbound traffic")
        return {"name": self.sandbox, "id": state.get("id"), "image_digest": state.get("image_digest"),
                "host_mounts": [], "network_denied": True, "mcp_mode": "static"}

    def call(self, root: str, action: str, args: dict, *, timeout: float = 60,
             protected: set[str] | None = None) -> dict:
        request = {"root": root, "action": action, "args": args,
                   "timeout": timeout, "protected": sorted(protected or set()),
                   "lock": self.lock, "limits": asdict(self.limits)}
        proc = subprocess.run(["sbx", "--no-input", "exec", "-i", self.sandbox,
                               "sudo", "-n", "/usr/bin/python3", "-I", "-c", HELPER],
                              input=json.dumps(request), capture_output=True, text=True, timeout=timeout + 15)
        if proc.returncode:
            raise RuntimeError("Sandbox RPC failed: " + proc.stderr[-2000:])
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            raise RuntimeError("Sandbox returned invalid RPC output") from None
        if not isinstance(result, dict) or type(result.get("ok")) is not bool:
            raise RuntimeError("Sandbox returned an invalid response")
        return result


class SandboxTools:
    def __init__(self, root: Path, transport: SandboxTransport, *, protected: set[str],
                 command_timeout: float = 60):
        self.root, self.transport, self.protected = root, transport, protected
        self.command_timeout = command_timeout
        self.remote = "/var/lib/formalwebapi-runs/agent-" + uuid.uuid4().hex
        self._require(transport.call(self.remote, "init", {"files": encode_files(root)}))

    @staticmethod
    def _require(result: dict) -> dict:
        if not result["ok"]:
            raise RuntimeError(result.get("error", "Sandbox operation failed"))
        return result

    def execute(self, action: str, args: dict) -> dict:
        if action == "ask_user":
            return {"ok": False, "error": "Unattended verification run; follow the fixed task contract"}
        if action not in {"list_dir", "read_file", "write_file", "edit_file", "run_command"}:
            return {"ok": False, "error": "Unknown agent action"}
        try:
            result = self.transport.call(self.remote, action, args, timeout=self.command_timeout,
                                         protected=self.protected)
            return {k: clip(v) if isinstance(v, str) else v for k, v in result.items()}
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            return {"ok": False, "error": str(error)}

    def sync(self) -> None:
        result = self._require(self.transport.call(self.remote, "snapshot", {}))
        files = result["files"]
        if len(files) > 2048:
            raise ValueError("Too many sandbox artifacts")
        decoded, total = {}, 0
        for name, value in files.items():
            path = workspace_path(self.root, name)
            data = base64.b64decode(value, validate=True)
            total += len(data)
            if total > 16 * 1024 * 1024:
                raise ValueError("Sandbox export exceeds 16 MiB")
            decoded[path] = data
        # Remove stale mirror files so deleted inputs cannot appear unchanged.
        for p in self.root.rglob("*"):
            if p.is_file() and p not in decoded:
                p.unlink()
        for p, data in decoded.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)


class SandboxEvaluator:
    def __init__(self, transport: SandboxTransport):
        self.transport, self.directories = transport, {}

    def run(self, argv: list[str], cwd: Path, timeout: float) -> tuple[int, str]:
        from .evaluate import AUDITOR
        files = encode_files(cwd)
        files["_trusted/CandidateAudit.lean"] = base64.b64encode(AUDITOR.read_bytes()).decode()
        remote = self.directories.get(cwd)
        action = "put" if remote else "init"
        if remote is None:
            remote = "/var/lib/formalwebapi-runs/evaluator-" + uuid.uuid4().hex
            self.directories[cwd] = remote
        try:
            SandboxTools._require(self.transport.call(remote, action, {"files": files}, timeout=timeout))
            args = ["/work/_trusted/CandidateAudit.lean" if arg == str(AUDITOR) else arg for arg in argv]
            result = self.transport.call(remote, "command", {"argv": args}, timeout=timeout)
            return result.get("exit_code", 127), result.get("stdout", "") + result.get("stderr", result.get("error", ""))
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            return 127, str(error)
