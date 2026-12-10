"""Atomic, create-only artifacts. Never expose this store to runtime workers."""
from __future__ import annotations

import difflib
import os
from pathlib import Path
import tempfile
import uuid

from ..schemas import Candidate, ImplementationProposal, safe_relative
from ..serialization import canonical_bytes, digest, parse_json, safe_read
from ..tasks import LoadedTask


def private_directory(path: Path) -> Path:
    """Reject symlink ancestors rather than resolving them into trusted paths."""
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError("artifact root cannot contain traversal")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise ValueError("artifact directories cannot be symlinks")
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            if not current.is_dir():
                raise ValueError("artifact directory is not a directory") from None
    return path


def write_once(root: Path, name: str, data: bytes) -> str:
    safe_relative(name)
    target = root / name
    private_directory(target.parent)
    fd, temporary = tempfile.mkstemp(prefix=".publish-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o400)
        # A hard link publishes a complete file and cannot replace any existing name.
        os.link(temporary, target, follow_symlinks=False)
        parent = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        os.unlink(temporary)
    return digest(data)


def ensure_once(root: Path, name: str, data: bytes) -> str:
    """Idempotent recovery only for exactly identical immutable bytes."""
    try:
        return write_once(root, name, data)
    except FileExistsError:
        if safe_read(root, name, limit=max(1_048_576, len(data))) != data:
            raise ValueError("existing immutable artifact differs") from None
        return digest(data)


class DuplicateCandidate(ValueError):
    pass


class ArtifactStore:
    def __init__(self, run: Path):
        self.run = private_directory(run)
        if self.run.stat().st_mode & 0o077:
            raise ValueError("run directory must be host-private (0700)")

    @classmethod
    def create(cls, output: Path) -> "ArtifactStore":
        root = private_directory(output)
        run = root / ("run-" + uuid.uuid4().hex)
        run.mkdir(mode=0o700)
        return cls(run)

    def snapshot_task(self, loaded: LoadedTask) -> None:
        write_once(self.run, "inputs/task.json", canonical_bytes(loaded.task))
        for name, data in loaded.source:
            write_once(self.run, "inputs/source/" + name, data)
        write_once(self.run, "inputs/fixtures.jsonl", loaded.fixture_bytes)
        write_once(self.run, "inputs/identity.json", canonical_bytes({
            "schema_version": 1, "task_digest": loaded.task_digest,
            "source_digest": loaded.source_digest, "fixture_digest": loaded.fixture_digest,
            "files": {name: digest(data) for name, data in loaded.source},
        }))

    def verify_task(self, loaded: LoadedTask) -> None:
        if safe_read(self.run, "inputs/task.json") != canonical_bytes(loaded.task):
            raise ValueError("immutable task contract changed")
        if safe_read(self.run, "inputs/fixtures.jsonl") != loaded.fixture_bytes:
            raise ValueError("immutable fixture changed")
        for name, data in loaded.source:
            if safe_read(self.run, "inputs/source/" + name) != data:
                raise ValueError("immutable source changed")
        identity = parse_json(safe_read(self.run, "inputs/identity.json"))
        if (identity["task_digest"], identity["source_digest"], identity["fixture_digest"]) != (
                loaded.task_digest, loaded.source_digest, loaded.fixture_digest):
            raise ValueError("immutable task identity changed")

    def add_candidate(self, proposal: ImplementationProposal, *, loaded: LoadedTask,
                      toolchain_digest: str, template_digest: str, model_revision: str,
                      prompt_version: str, iteration: int) -> Candidate:
        self.verify_task(loaded)
        implementation = proposal.lean_body.encode("utf-8")
        implementation_digest = digest(implementation)
        identity = {"schema_version": 1, "task_digest": loaded.task_digest,
                    "source_digest": loaded.source_digest, "implementation_digest": implementation_digest,
                    "toolchain_digest": toolchain_digest, "template_digest": template_digest}
        candidate_id = digest(canonical_bytes(identity))
        name = "candidates/" + candidate_id.removeprefix("sha256:")
        if (self.run / name).exists() or (self.run / name).is_symlink():
            raise DuplicateCandidate(candidate_id)
        parent_body = ""
        if proposal.base_candidate_id:
            parent_name = "candidates/" + proposal.base_candidate_id.removeprefix("sha256:")
            parent = Candidate.model_validate(parse_json(safe_read(self.run, parent_name + "/candidate.json")))
            if parent.candidate_id != proposal.base_candidate_id or parent.task_digest != loaded.task_digest:
                raise ValueError("repair parent belongs to a different task or identity")
            parent_data = safe_read(self.run, parent.artifact)
            if digest(parent_data) != parent.implementation_digest:
                raise ValueError("repair parent implementation changed")
            parent_body = parent_data.decode("utf-8")
        candidate = Candidate(schema_version=1, candidate_id=candidate_id, parent_id=proposal.base_candidate_id,
                              **{k: v for k, v in identity.items() if k != "schema_version"},
                              model_revision=model_revision, prompt_version=prompt_version, iteration=iteration,
                              creation_mode="repair" if proposal.base_candidate_id else "translation",
                              artifact=name + "/Implementation.lean")
        patch = "".join(difflib.unified_diff(parent_body.splitlines(keepends=True),
                                            proposal.lean_body.splitlines(keepends=True),
                                            fromfile="parent/Implementation.lean", tofile="Implementation.lean"))
        # Metadata is the commit marker: readers ignore incomplete directories.
        write_once(self.run, name + "/Implementation.lean", implementation)
        write_once(self.run, name + "/proposal.json", canonical_bytes(proposal))
        write_once(self.run, name + "/patch.diff", patch.encode("utf-8"))
        write_once(self.run, name + "/candidate.json", canonical_bytes(candidate))
        return candidate
