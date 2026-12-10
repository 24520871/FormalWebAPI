"""Host-controlled counterexample replay against pinned original source bytes."""
from __future__ import annotations

from .analyzer.python_ast import analyze
from .config import Config
from .executors.sandbox_backend import RealSandboxBackend
from .orchestrator import load_candidate
from .schemas import FormalizationTask, InputCase, safe_relative
from .serialization import canonical_bytes, digest, parse_json, safe_read
from .storage.artifacts import ArtifactStore, write_once
from .storage.run import code_identity, identities
from .tasks import LoadedTask
from .verifier.reports import Counterexample
from .verifier.semantic import SemanticVerifier


def replay_counterexample(run, counterexample_id):
    safe_relative(counterexample_id)
    if "/" in counterexample_id:
        raise ValueError("expected a counterexample ID, not a path")
    source_store = ArtifactStore(run)
    manifest = parse_json(safe_read(source_store.run, "manifest.json"))
    if manifest["identity"]["code_digest"] != code_identity():
        raise ValueError("replay requires the recorded verifier code revision")
    config = Config.model_validate(manifest["config"])
    task = FormalizationTask.model_validate(parse_json(safe_read(source_store.run, "inputs/task.json")))
    source = tuple((name, safe_read(source_store.run, "inputs/source/" + name)) for name in task.source.files)
    fixtures = safe_read(source_store.run, "inputs/fixtures.jsonl")
    loaded = LoadedTask(task, source, tuple(InputCase.model_validate(parse_json(line)) for line in fixtures.splitlines()), fixtures,
                        digest(canonical_bytes({name: digest(data) for name, data in source})), digest(canonical_bytes(task)), digest(fixtures))
    source_store.verify_task(loaded)
    identity = manifest["identity"]
    if (loaded.source_digest, loaded.task_digest, loaded.fixture_digest) != (identity["source_digest"], identity["task_digest"], identity["fixture_digest"]):
        raise ValueError("original task snapshot digest mismatch")
    current = identities(loaded, config, None)
    if any(current[key] != value for key, value in identity.items() if key != "model_settings_digest"):
        raise ValueError("replay requires the recorded source, toolchain and runtime image")
    item = Counterexample.model_validate(parse_json(safe_read(source_store.run, "counterexamples/" + counterexample_id + ".json")))
    if item.id != counterexample_id or item.source_digest != loaded.source_digest:
        raise ValueError("counterexample identity mismatch")
    candidate, body = load_candidate(source_store, item.candidate_id)
    store = ArtifactStore.create(config.repository_path(config.output_dir))
    store.snapshot_task(loaded)
    with RealSandboxBackend(store, loaded, analyze(loaded), config) as backend:
        if backend.template_digest != identity["template_digest"]:
            raise ValueError("replay requires the recorded worker templates")
        build = backend.build(body)
        if not build.workspace_id:
            result = {"schema_version": 1, "status": "UNRESOLVED", "reason": "BUILD_FAILED", "directory": str(store.run)}
        else:
            evidence = SemanticVerifier(backend).case(build.workspace_id, item.input)
            confirmed = (evidence.confirmed and evidence.comparison == item.category
                         and evidence.reference.result.outcome == item.expected and evidence.actual.outcome == item.actual)
            result = {"schema_version": 1, "status": "CONFIRMED" if confirmed else "UNRESOLVED",
                      "counterexample_id": item.id, "original_run": source_store.run.name,
                      "directory": str(store.run), "evidence": evidence.model_dump(mode="json"), "assurance": "NONE"}
    write_once(store.run, "replay.json", canonical_bytes(result))
    return result
