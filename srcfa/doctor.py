"""Readiness checks use existing sandbox lifecycle; never host Lean execution."""
from __future__ import annotations

import base64
import importlib.metadata
import shutil
import subprocess
import sys
import uuid

from .config import Config, ROOT
from .serialization import canonical_bytes, digest, safe_read


def doctor(config: Config, *, probe_sandbox: bool) -> dict:
    checks = {"python": {"status": "PASS", "version": sys.version.split()[0]},
              "model": {"status": "NOT_CONFIGURED" if config.endpoint_config is None else "NOT_CHECKED",
                        "required_for": "M4 translation, not task ingestion"},
              "srcfa_execution": {"status": "AVAILABLE", "scope": "closed scalar expression policy; empirical translation acceptance only"}}
    for package in ("PyYAML", "pydantic"):
        checks[package] = {"status": "PASS", "version": importlib.metadata.version(package)}
    checks["sandbox_cli"] = {"status": "PASS" if shutil.which("sbx") else "MISSING"}
    try:
        from harness.sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock
        from harness.sandbox_executor import SandboxTransport
        lock_path = config.repository_path(config.runtime_lock)
        lock = runtime_lock(lock_path)
        checks["toolchain"] = {"status": "PASS", "pin": lock["lean_toolchain"],
                               "lock_digest": digest(safe_read(lock_path.parent, lock_path.name))}
        if not probe_sandbox:
            checks["isolation_probe"] = {"status": "NOT_RUN", "reason": "use --probe-sandbox"}
        elif checks["sandbox_cli"]["status"] == "MISSING":
            checks["isolation_probe"] = {"status": "INFRA_ERROR", "reason": "sbx executable is missing"}
        else:
            from .storage.artifacts import ArtifactStore
            store = ArtifactStore.create(config.repository_path(config.output_dir))
            checks["isolation_probe"] = {"status": "INFRA_ERROR", "directory": str(store.run)}
            lifecycle = DisposableSandboxes(store.run, lock=lock, limits=SandboxLimits())
            try:
                with lifecycle:
                    transport = SandboxTransport(lifecycle.names["eval"], lock=lock, limits=SandboxLimits())
                    probe = ('def canAccess (u o : Int) (admin : Bool) : Bool := admin || (u == o)\n'
                             'example (u o : Int) : canAccess u o true = true := by rfl\n'
                             'def main : IO Unit := IO.println (canAccess (-1) 2 true)\n')
                    files = {name: base64.b64encode(safe_read(ROOT, name)).decode("ascii")
                             for name in ("lean-toolchain", "lakefile.lean", "lake-manifest.json")}
                    files["Probe.lean"] = base64.b64encode(probe.encode("utf-8")).decode("ascii")
                    remote = "/var/lib/formalwebapi-runs/srcfa-probe-" + uuid.uuid4().hex
                    init = transport.call(remote, "init", {"files": files}, timeout=30)
                    if not init.get("ok"):
                        raise RuntimeError(str(init))
                    result = transport.call(remote, "command", {"argv": ["lake", "env", "lean", "--run", "Probe.lean"]}, timeout=30)
                    checks["isolation_probe"].update(result=result, lean=init.get("lean"))
                    if not result.get("ok") or result.get("exit_code") != 0 or result.get("stdout", "").strip() != "true":
                        raise RuntimeError("Lean compiler/execution probe failed")
                checks["isolation_probe"].update(status="PASS", cleanup_complete=lifecycle.state["cleanup_complete"])
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                checks["isolation_probe"].update(status="INFRA_ERROR", reason=str(error)[:4000],
                                                  cleanup_complete=lifecycle.state["cleanup_complete"])
            from .storage.artifacts import write_once
            write_once(store.run, "doctor.json", canonical_bytes({"schema_version": 1, "checks": checks}))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        checks["toolchain"] = {"status": "INFRA_ERROR", "reason": str(error)[:4000]}
    ready = all(checks.get(name, {}).get("status") == "PASS"
                for name in ("python", "pydantic", "PyYAML", "toolchain", "sandbox_cli", "isolation_probe"))
    return {"schema_version": 1, "status": "READY_FOR_TRANSLATION" if ready else "NOT_READY",
            "checks": checks, "assurance": "NONE"}
