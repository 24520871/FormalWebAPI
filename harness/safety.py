"""Workspace path checks and human approval for host-side commands.

These checks do not isolate a shell process. Use a container before trusting
commands produced by an adversarial model or untrusted task input.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable


class Refused(Exception):
    """A proposed action was not approved."""


def workspace_path(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("path must be a nonempty workspace-relative string")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("path must stay inside the workspace")
    base = root.resolve(strict=True)
    target = (base / relative).resolve()
    if not target.is_relative_to(base):
        raise ValueError("path resolves outside the workspace")
    return target


_DANGEROUS = re.compile(
    r"(?i)(?:^|[^\w])(?:rm|sudo|su|mkfs(?:\.\w+)?|dd|shutdown|reboot|"
    r"kill(?:all)?|pkill|chmod|chown|mount|umount|truncate|"
    r"curl|wget|ssh|scp|nc|eval|exec)(?:\s|$)|"
    r"(?:>|<|[;&|`]|\$\()"
)


def approve_command(command: str, confirm: Callable[[str], bool], *, confirm_all: bool = True) -> None:
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        raise ValueError("command must be a nonempty shell string")
    if (confirm_all or _DANGEROUS.search(command)) and not confirm(
        f"Run host command in workspace? {command[:200]} [y/N] "
    ):
        raise Refused("User declined command (or no interactive approval available)")
