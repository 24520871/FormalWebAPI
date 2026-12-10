"""Append-only, hash-chained host audit. No arbitrary model fields in events."""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path

from ..schemas import Digest, Identifier, NonnegativeInt, Versioned
from ..serialization import canonical_bytes, digest, parse_json, safe_read


class AuditEvent(Versioned):
    sequence: NonnegativeInt
    timestamp: str
    event: Identifier
    task_digest: Digest
    evidence_digest: Digest | None
    previous: Digest | None


def verify_events(data: bytes) -> list[AuditEvent]:
    if data and not data.endswith(b"\n"):
        raise ValueError("incomplete audit frame")
    events, previous = [], None
    for line in data.splitlines():
        event = AuditEvent.model_validate(parse_json(line))
        if event.sequence != len(events) or event.previous != previous:
            raise ValueError("broken audit event chain")
        events.append(event)
        previous = digest(canonical_bytes(event))
    return events


def append_event(root: Path, event: str, *, task_digest: str, evidence_digest: str | None = None) -> None:
    fd = os.open(root / "events.jsonl", os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        existing = safe_read(root, "events.jsonl", limit=16 * 1_048_576)
        history = verify_events(existing)
        item = AuditEvent(schema_version=1, sequence=len(history), timestamp=datetime.now(timezone.utc).isoformat(),
                          event=event, task_digest=task_digest, evidence_digest=evidence_digest,
                          previous=digest(canonical_bytes(history[-1])) if history else None)
        data = canonical_bytes(item) + b"\n"
        if os.write(fd, data) != len(data):
            raise OSError("incomplete audit write")
        os.fsync(fd)
    finally:
        os.close(fd)
