"""Explicit ReAct actions on an exported, per-run task workspace."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Callable

from .safety import Refused, approve_command, workspace_path


def clip(text: str, limit: int = 5000) -> str:
    if len(text) <= limit:
        return text
    head = limit // 2
    return text[:head] + f"\n... [{len(text) - limit} characters omitted] ...\n" + text[-(limit - head):]


class WorkspaceTools:
    def __init__(self, root: Path, *, confirm: Callable[[str], bool],
                 confirm_all: bool = True, command_timeout: float = 60,
                 protected: set[str] | None = None,
                 read_char_limit: int | None = None,
                 writable_outputs: set[str] | None = None):
        self.root = root.resolve(strict=True)
        self.confirm = confirm
        self.confirm_all = confirm_all
        self.command_timeout = command_timeout
        self.protected = protected or set()
        self.read_char_limit = read_char_limit
        self.writable_outputs = writable_outputs

    def _writable(self, path: str) -> Path:
        target = workspace_path(self.root, path)
        relative = target.relative_to(self.root).as_posix()
        if self.writable_outputs is not None and relative not in self.writable_outputs:
            raise ValueError("This task only accepts written output at: "
                             + ", ".join(sorted(self.writable_outputs)))
        if relative in self.protected:
            raise ValueError("provided task input is read-only")
        return target

    def execute(self, action: str, args: dict) -> dict:
        if not isinstance(args, dict):
            return {"ok": False, "error": "args must be a JSON object"}
        try:
            if action == "list_dir":
                target = workspace_path(self.root, args["path"])
                if not target.is_dir():
                    raise ValueError("not a directory")
                files = sorted(p.relative_to(self.root).as_posix()
                               for p in target.rglob("*") if not p.is_symlink())
                return {"ok": True, "entries": files[:200], "truncated": len(files) > 200}
            if action == "read_file":
                target = workspace_path(self.root, args["path"])
                start = args.get("start_line", 1)
                if type(start) is not int or start < 1:
                    raise ValueError("start_line must be a positive integer (e.g. 23)")
                end = args.get("end_line", start + 199)
                if (type(start) is not int or type(end) is not int
                        or start < 1 or end < start or end - start > 499):
                    raise ValueError("invalid line range (maximum 500 lines)")
                lines = target.read_text(encoding="utf-8").splitlines()
                if self.read_char_limit is not None:
                    selected = []
                    size = 0
                    for number in range(start, min(end, len(lines)) + 1):
                        line = f"{number}: {lines[number - 1]}"
                        if selected and size + len(line) + 1 > self.read_char_limit:
                            break
                        if len(line) > self.read_char_limit:
                            line = line[:self.read_char_limit]
                        selected.append(line)
                        size += len(line) + 1
                    next_line = start + len(selected)
                    return {"ok": True, "content": "\n".join(selected),
                            "next_line": next_line if next_line <= min(end, len(lines)) else None,
                            "total_lines": len(lines)}
                return {"ok": True, "content": clip("\n".join(
                    f"{number}: {lines[number - 1]}"
                    for number in range(start, min(end, len(lines)) + 1)))}
            if action == "write_file":
                target = self._writable(args["path"])
                content = args["content"]
                if not isinstance(content, str):
                    raise ValueError("content must be text")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                return {"ok": True, "written": target.relative_to(self.root).as_posix()}
            if action == "edit_file":
                target = self._writable(args["path"])
                old, new = args["old_text"], args["new_text"]
                if not isinstance(old, str) or not old or not isinstance(new, str):
                    raise ValueError("old_text must be nonempty; new_text must be text")
                text = target.read_text(encoding="utf-8")
                if text.count(old) != 1:
                    raise ValueError("old_text must occur exactly once")
                target.write_text(text.replace(old, new, 1), encoding="utf-8")
                return {"ok": True, "edited": target.relative_to(self.root).as_posix()}
            if action == "run_command":
                command = args["command"]
                approve_command(command, self.confirm, confirm_all=self.confirm_all)
                # Avoid handing the model credential and other ambient secrets to
                # the shell. This is defense-in-depth, NOT filesystem isolation.
                env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "LEAN_PATH")
                       if key in os.environ}
                env["HOME"] = str(self.root)
                # HOME is deliberately sandboxed to the per-run workspace,
                # but elan needs the preinstalled toolchain under the runner's
                # actual home. Never let it try to download Lean at runtime.
                env["ELAN_HOME"] = os.environ.get("ELAN_HOME", str(Path.home() / ".elan"))
                toolchain = self.root / "lean-toolchain"
                if toolchain.is_file():
                    env["ELAN_TOOLCHAIN"] = toolchain.read_text(encoding="utf-8").strip()
                process = subprocess.Popen(
                    command, shell=True, executable="/bin/sh", cwd=self.root, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    start_new_session=(os.name == "posix"),
                )
                try:
                    stdout, stderr = process.communicate(timeout=self.command_timeout)
                except subprocess.TimeoutExpired:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                    stdout, stderr = process.communicate()
                    return {"ok": False, "exit_code": 124, "stdout": clip(stdout),
                            "stderr": clip(stderr + "\nCommand timed out")}
                return {"ok": process.returncode == 0, "exit_code": process.returncode,
                        "stdout": clip(stdout), "stderr": clip(stderr)}
            if action == "ask_user":
                question = args["question"]
                if not isinstance(question, str) or not question.strip():
                    raise ValueError("question must be nonempty")
                if not sys.stdin.isatty():
                    return {"ok": False, "error": "No interactive terminal; user input unavailable"}
                return {"ok": True, "answer": input(question + "\n> ")}
            raise ValueError(f"unknown action: {action}")
        except (KeyError, TypeError, ValueError, OSError, Refused) as error:
            return {"ok": False, "error": str(error)}
