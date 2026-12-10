"""Task ingestion reads bytes only; reference code is never imported on host."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .schemas import FormalizationTask, InputCase
from .serialization import canonical_bytes, digest, load_yaml, parse_json, safe_read


@dataclass(frozen=True)
class LoadedTask:
    task: FormalizationTask
    source: tuple[tuple[str, bytes], ...]
    fixtures: tuple[InputCase, ...]
    fixture_bytes: bytes
    source_digest: str
    task_digest: str
    fixture_digest: str


def load_task(path: Path) -> LoadedTask:
    task = FormalizationTask.model_validate(load_yaml(path))
    if task.fixtures in task.source.files or path.name in (*task.source.files, task.fixtures):
        raise ValueError("manifest, source and fixture paths must be distinct")
    source = tuple((name, safe_read(path.parent, name)) for name in task.source.files)
    if sum(len(data) for _, data in source) > 1_048_576:
        raise ValueError("combined source exceeds 1 MiB")
    # Confirm valid UTF-8, without importing/compiling/executing user source.
    for _, data in source:
        data.decode("utf-8")
    fixture_bytes = safe_read(path.parent, task.fixtures)
    fixtures, ids = [], set()
    for line in fixture_bytes.splitlines():
        if not line.strip():
            raise ValueError("blank fixture frames are not permitted")
        case = InputCase.model_validate(parse_json(line, limit=task.validation.max_input_bytes))
        if case.case_id in ids:
            raise ValueError(f"duplicate fixture case ID: {case.case_id}")
        ids.add(case.case_id)
        if tuple(arg.type for arg in case.args) != task.interface.input_types:
            raise ValueError(f"fixture {case.case_id} is outside the declared input domain")
        fixtures.append(case)
    if not fixtures:
        raise ValueError("at least one public development fixture is required")
    source_digest = digest(canonical_bytes({name: digest(data) for name, data in source}))
    task_digest = digest(canonical_bytes(task))
    return LoadedTask(task, source, tuple(fixtures), fixture_bytes, source_digest, task_digest, digest(fixture_bytes))
