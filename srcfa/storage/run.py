"""Shared run snapshots and exact identity checks for guarded continuation."""
from __future__ import annotations

import time

from harness.interfaces import settings_dict
from harness.sandbox_lifecycle import runtime_lock

from ..config import ROOT
from ..executors.sandbox_backend import template_identity
from ..serialization import canonical_bytes, digest, parse_json, safe_read
from .artifacts import ArtifactStore, write_once
from .audit import append_event


def code_identity() -> str:
    names = [p.relative_to(ROOT).as_posix() for p in (ROOT / "srcfa").rglob("*.py") if "tests" not in p.parts]
    names += ["harness/sandbox_executor.py", "harness/sandbox_worker.py", "harness/sandbox_lifecycle.py",
              "benchmarks/vampi/verification/evaluators/CandidateAudit.lean"]
    return digest(canonical_bytes({name: digest(safe_read(ROOT, name)) for name in sorted(names)}))


def identities(loaded, config, settings):
    toolchain = {name: safe_read(ROOT, name) for name in ("lean-toolchain", "lakefile.lean", "lake-manifest.json")}
    lock = runtime_lock(config.repository_path(config.runtime_lock))
    return {"schema_version": 1, "task_digest": loaded.task_digest, "source_digest": loaded.source_digest,
            "fixture_digest": loaded.fixture_digest, "config_digest": digest(canonical_bytes(config)),
            "toolchain_digest": digest(canonical_bytes({name: digest(data) for name, data in toolchain.items()})),
            "runtime_lock_digest": digest(canonical_bytes(lock)), "template_digest": template_identity(),
            "code_digest": code_identity(), "model_settings_digest": digest(canonical_bytes(settings_dict(settings))) if settings else None}


def prepare_run(loaded, config, settings, *, resume=None):
    identity = identities(loaded, config, settings)
    if resume is not None:
        store = ArtifactStore(resume)
        manifest = parse_json(safe_read(store.run, "manifest.json"))
        expected = {"schema_version", "run_id", "identity", "started_at_unix", "config", "model_settings", "model_revision", "model_revision_status"}
        if (set(manifest) != expected or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
                or manifest["run_id"] != store.run.name or canonical_bytes(manifest["config"]) != canonical_bytes(config)):
            raise ValueError("invalid run manifest")
        if manifest.get("identity") != identity:
            raise ValueError("resume requires identical task, config, model, toolchain and verifier hashes")
        store.verify_task(loaded)
        if (store.run / "final/translation.json").exists():
            raise ValueError("terminal runs are immutable; start a new run")
        return store, manifest
    store = ArtifactStore.create(config.repository_path(config.output_dir))
    store.snapshot_task(loaded)
    manifest = {"schema_version": 1, "run_id": store.run.name, "identity": identity,
                "started_at_unix": time.time(), "config": config.model_dump(mode="json"),
                "model_settings": settings_dict(settings) if settings else None,
                "model_revision": config.model_revision,
                "model_revision_status": "DECLARED" if config.model_revision else "UNPINNED_PROVIDER_ALIAS" if settings else "NOT_CONFIGURED"}
    sha = write_once(store.run, "manifest.json", canonical_bytes(manifest))
    for name in ("lean-toolchain", "lakefile.lean", "lake-manifest.json"):
        write_once(store.run, "toolchain/" + name, safe_read(ROOT, name))
    write_once(store.run, "toolchain/runtime-lock.json", canonical_bytes(runtime_lock(config.repository_path(config.runtime_lock))))
    append_event(store.run, "INGEST", task_digest=loaded.task_digest, evidence_digest=sha)
    return store, manifest
