"""Bounded JSON/YAML parsing, canonical bytes and safe task-file reads."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat

import yaml

from .schemas import Record, safe_relative

MAX_DOCUMENT_BYTES = 1_048_576


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate mapping key: {key}")
        result[key] = value
    return result


class UniqueLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are not supported")
        return super().compose_node(parent, index)


def _mapping(loader, node):
    return unique_pairs((loader.construct_object(k, deep=True), loader.construct_object(v, deep=True))
                        for k, v in node.value)


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def parse_json(data: bytes | str, *, limit: int = MAX_DOCUMENT_BYTES):
    if len(data if isinstance(data, bytes) else data.encode("utf-8")) > limit:
        raise ValueError("JSON document exceeds byte limit")
    def reject_constant(value):
        raise ValueError(f"non-finite JSON number: {value}")
    return json.loads(data, object_pairs_hook=unique_pairs, parse_constant=reject_constant)


def canonical_bytes(value) -> bytes:
    if isinstance(value, Record):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def safe_read(root: Path, name: str, *, limit: int = MAX_DOCUMENT_BYTES) -> bytes:
    """Traverse using directory FDs: reject symlinks, FIFO/devices and traversal."""
    safe_relative(name)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parts = name.split("/")
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("input must be a regular file")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                data = handle.read(limit + 1)
            if len(data) > limit:
                raise ValueError("file exceeds byte limit")
            return data
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def load_yaml(path: Path):
    raw = safe_read(path.parent, path.name)
    return yaml.load(raw.decode("utf-8"), Loader=UniqueLoader)
