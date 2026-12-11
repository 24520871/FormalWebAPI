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
                 protected: set[str] | None = None):
        self.root = root.resolve(strict=True)
        self.confirm = confirm
        self.confirm_all = confirm_all
        self.command_timeout = command_timeout
        self.protected = protected or set()

    def _writable(self, path: str) -> Path:
        target = workspace_path(self.root, path)
        if target.relative_to(self.root).as_posix() in self.protected:
            raise ValueError("provided task input is read-only")
        return target

    def _check(self) -> dict:
        """Fixed, non-interactive check: build the exported inputs, then compile Candidate.lean.

        Unlike run_command this runs exactly two fixed argv lists (no shell, no model-supplied text), so it
        needs no confirmation. Credentials are removed from the environment."""
        if not (self.root / "Candidate.lean").is_file():
            return {"ok": False, "error": "Candidate.lean does not exist yet; write it first"}
        env = {key: value for key, value in os.environ.items()
               if not any(word in key.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD"))}
        output = ""
        for argv in (["lake", "build"], ["lake", "env", "lean", "Candidate.lean"]):
            try:
                done = subprocess.run(argv, cwd=self.root, env=env, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=max(self.command_timeout, 600))
            except (OSError, subprocess.TimeoutExpired) as error:
                return {"ok": False, "exit_code": None, "output": clip(f"{' '.join(argv)}: {error}")}
            output = (done.stdout + done.stderr).strip()
            if done.returncode != 0:
                return {"ok": False, "exit_code": done.returncode, "output": clip(f"$ {' '.join(argv)}\n{output}")}
        return {"ok": True, "exit_code": 0, "output": clip(output) or "Candidate.lean compiles"}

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
                end = args.get("end_line", start + 199)
                if (type(start) is not int or type(end) is not int
                        or start < 1 or end < start or end - start > 499):
                    raise ValueError("invalid line range (maximum 500 lines)")
                lines = target.read_text(encoding="utf-8").splitlines()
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
            if action == "check":
                return self._check()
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
