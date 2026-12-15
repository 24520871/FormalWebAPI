"""Explicit ReAct actions on an exported, per-run task workspace."""
from __future__ import annotations

import hashlib
import os
import re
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


def lean_code_only(source: str) -> str:
    """Mask Lean strings and nested comments before checking source tokens."""
    code = []
    pos = 0
    depth = 0
    in_string = False
    while pos < len(source):
        current = source[pos]
        pair = source[pos:pos + 2]
        if depth:
            if pair == "/-":
                depth += 1
                code.extend((" ", " "))
                pos += 2
            elif pair == "-/":
                depth -= 1
                code.extend((" ", " "))
                pos += 2
            else:
                code.append("\n" if current == "\n" else " ")
                pos += 1
        elif in_string:
            if current == "\\":
                span = source[pos:pos + 2]
                code.extend("\n" if char == "\n" else " " for char in span)
                pos += len(span)
            else:
                code.append("\n" if current == "\n" else " ")
                in_string = current != '"'
                pos += 1
        elif pair == "--":
            end = source.find("\n", pos)
            stop = len(source) if end < 0 else end
            code.extend(" " * (stop - pos))
            pos = stop
        elif pair == "/-":
            code.extend((" ", " "))
            depth = 1
            pos += 2
        elif current == '"':
            code.append(" ")
            in_string = True
            pos += 1
        else:
            code.append(current)
            pos += 1
    return "".join(code)


def forbidden_lean_construct(source: str) -> str | None:
    """Find T1 forbidden code tokens, ignoring Lean strings and nested comments."""
    clean = lean_code_only(source)
    match = re.search(r"\b(?:sorry|admit|axiom)\b|(?m:^\s*(?:(?:private|protected|noncomputable)\s+)*constant\b)",
                      clean)
    return match.group().strip().split()[-1] if match else None


def lean_placeholder_hole(source: str) -> bool:
    """Reject explicit term holes and trivial T1 placeholder handle bodies."""
    code = lean_code_only(source)
    if re.search(r"(?m)^\s*_\s*$|:=\s*_(?![\w'])", code):
        return True
    for match in re.finditer(
            r'(?m)^[ \t]*def\s+handle\b[^\n]*:=\s*"(?:|placeholder)"\s*(?:--[^\n]*)?$',
            source):
        # The raw line might be inside a block comment. Check its declaration
        # prefix against the comment/string-masked source before rejecting it.
        if re.match(r"[ \t]*def\s+handle\b", code[match.start():]):
            return True
    return False


class WorkspaceTools:
    def __init__(self, root: Path, *, confirm: Callable[[str], bool],
                  confirm_all: bool = True, command_timeout: float = 60,
                  protected: set[str] | None = None,
                  read_char_limit: int | None = None,
                  writable_outputs: set[str] | None = None,
                  candidate_check: bool = False):
        self.root = root.resolve(strict=True)
        self.confirm = confirm
        self.confirm_all = confirm_all
        self.command_timeout = command_timeout
        self.protected = protected or set()
        self.read_char_limit = read_char_limit
        self.writable_outputs = writable_outputs
        self.candidate_check = candidate_check
        self._candidate_checks: dict[str, dict] = {}

    def _cached_candidate_failure(self, source: str) -> dict | None:
        previous = self._candidate_checks.get(
            hashlib.sha256(source.encode("utf-8")).hexdigest())
        if previous is None or previous.get("ok"):
            return None
        return {"ok": False,
                "error": "Candidate.lean matches a previously failed compilation; "
                         "fix the first Lean error before resubmitting this source.",
                "previous_exit_code": previous["exit_code"],
                "previous_stdout": previous["stdout"][:1800]}

    def _writable(self, path: str) -> Path:
        target = workspace_path(self.root, path)
        relative = target.relative_to(self.root).as_posix()
        if self.writable_outputs is not None and relative not in self.writable_outputs:
            raise ValueError("This task only accepts written output at: "
                             + ", ".join(sorted(self.writable_outputs)))
        if relative in self.protected:
            raise ValueError("provided task input is read-only")
        return target

    def _check(self) -> dict:
        """Fixed check for non-T1 tasks; require approval before running model-written Lean."""
        if not (self.root / "Candidate.lean").is_file():
            return {"ok": False, "error": "Candidate.lean does not exist yet; write it first"}
        if not self.confirm("Run Lean compiler for Candidate.lean in workspace? [y/N] "):
            return {"ok": False, "error": "User declined Lean compilation (or no interactive approval available)"}
        env = {key: value for key, value in os.environ.items()
               if not any(word in key.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD"))}
        output = ""
        for argv in (["lake", "build"], ["lake", "env", "lean", "Candidate.lean"]):
            try:
                done = subprocess.run(argv, cwd=self.root, env=env, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=self.command_timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                return {"ok": False, "exit_code": None, "output": clip(f"{' '.join(argv)}: {error}")}
            output = (done.stdout + done.stderr).strip()
            if done.returncode != 0:
                return {"ok": False, "exit_code": done.returncode, "output": clip(f"$ {' '.join(argv)}\n{output}")}
        return {"ok": True, "exit_code": 0, "output": clip(output) or "Candidate.lean compiles"}

    def execute(self, action: str, args: dict) -> dict:
        if not isinstance(args, dict):
            return {"ok": False, "error": "args must be a JSON object"}
        # Keep older T1 prompts compatible with the fixed, approved compiler
        # action. Only this exact shell-free command gets the check/cache path.
        if (self.candidate_check and action == "run_command"
                and args.get("command") == "lake env lean Candidate.lean"):
            return self.execute("check_candidate", {})
        try:
            required = {
                "list_dir": ("path",), "read_file": ("path",),
                "write_file": ("path", "content"),
                "edit_file": ("path", "old_text", "new_text"),
                "run_command": ("command",), "ask_user": ("question",),
            }.get(action, ())
            missing = [name for name in required if name not in args]
            if missing:
                raise ValueError(f"{action} requires argument(s): {', '.join(missing)}"
                                 + ("; for T1 you can instead submit the complete "
                                    "Candidate.lean as one standalone ```lean block"
                                    if self.candidate_check and action in {"write_file", "edit_file"}
                                    else ""))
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
                if self.candidate_check:
                    if not content.strip():
                        raise ValueError("Candidate.lean must not be empty or whitespace-only; "
                                         "write a complete implementation before compiling")
                    forbidden = forbidden_lean_construct(content)
                    if forbidden:
                        raise ValueError(f"T1 forbids {forbidden} in Candidate.lean; implement the behavior instead")
                    if lean_placeholder_hole(content):
                        raise ValueError("T1 forbids an unresolved Lean `_` term hole "
                                         "or a placeholder handle body in Candidate.lean")
                    cached = self._cached_candidate_failure(content)
                    if cached is not None:
                        return cached
                if self.candidate_check and target.is_file() and target.read_text(encoding="utf-8") == content:
                    raise ValueError("Candidate.lean is identical to the current file; make a substantive edit")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                return {"ok": True, "written": target.relative_to(self.root).as_posix()}
            if action == "edit_file":
                target = self._writable(args["path"])
                old, new = args["old_text"], args["new_text"]
                if not isinstance(old, str) or not old or not isinstance(new, str):
                    raise ValueError("old_text must be nonempty; new_text must be text")
                if self.candidate_check and old == new:
                    raise ValueError("edit_file would not change Candidate.lean")
                text = target.read_text(encoding="utf-8")
                if text.count(old) != 1:
                    raise ValueError("old_text must occur exactly once")
                replacement = text.replace(old, new, 1)
                if self.candidate_check:
                    if not replacement.strip():
                        raise ValueError("Candidate.lean must not be empty or whitespace-only; "
                                         "write a complete implementation before compiling")
                    forbidden = forbidden_lean_construct(replacement)
                    if forbidden:
                        raise ValueError(f"T1 forbids {forbidden} in Candidate.lean; implement the behavior instead")
                    if lean_placeholder_hole(replacement):
                        raise ValueError("T1 forbids an unresolved Lean `_` term hole "
                                         "or a placeholder handle body in Candidate.lean")
                    cached = self._cached_candidate_failure(replacement)
                    if cached is not None:
                        return cached
                target.write_text(replacement, encoding="utf-8")
                return {"ok": True, "edited": target.relative_to(self.root).as_posix()}
            if action in {"run_command", "check_candidate"}:
                candidate_hash = None
                if action == "check_candidate":
                    if not self.candidate_check:
                        raise ValueError("candidate check is unavailable for this task")
                    if args:
                        raise ValueError("check_candidate takes no arguments")
                    candidate = workspace_path(self.root, "Candidate.lean")
                    if not candidate.is_file() or candidate.is_symlink():
                        raise ValueError("write Candidate.lean before checking it")
                    source = candidate.read_text(encoding="utf-8")
                    if not source.strip():
                        raise ValueError("Candidate.lean is empty or whitespace-only; "
                                         "write a complete implementation before compiling")
                    forbidden = forbidden_lean_construct(source)
                    if forbidden:
                        raise ValueError(f"T1 forbids {forbidden} in Candidate.lean; implement the behavior instead")
                    if lean_placeholder_hole(source):
                        raise ValueError("T1 forbids an unresolved Lean `_` term hole "
                                         "or a placeholder handle body in Candidate.lean")
                    candidate_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
                    previous = self._candidate_checks.get(candidate_hash)
                    if previous is not None:
                        return {"ok": False, "error": "Candidate.lean unchanged since its last compile; "
                                "edit it before checking again (or finish if it passed).",
                                "previous_exit_code": previous["exit_code"],
                                "previous_stdout": previous["stdout"]}
                    if not self.confirm("Run Lean compiler for Candidate.lean in workspace? [y/N] "):
                        raise Refused("User declined Lean compilation (or no interactive approval available)")
                    command = ["lake", "env", "lean", "Candidate.lean"]
                else:
                    command = args["command"]
                    approve_command(command, self.confirm, confirm_all=self.confirm_all)
                # Avoid handing the model credential and other ambient secrets to
                # the shell. This is defense-in-depth, NOT filesystem isolation.
                env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "LEAN_PATH")
                       if key in os.environ}
                env["HOME"] = str(self.root)
                # HOME is deliberately sandboxed to the per-run workspace,
                # but elan needs the preinstalled toolchain under the runner's
                # actual home. The caller may invoke Python via its absolute
                # venv path with an interactive PATH that omits ~/.elan/bin.
                # Never let it try to download Lean at runtime.
                env["ELAN_HOME"] = os.environ.get("ELAN_HOME", str(Path.home() / ".elan"))
                env["PATH"] = str(Path(env["ELAN_HOME"]) / "bin") + os.pathsep + env.get("PATH", os.defpath)
                toolchain = self.root / "lean-toolchain"
                if toolchain.is_file():
                    env["ELAN_TOOLCHAIN"] = toolchain.read_text(encoding="utf-8").strip()
                process = subprocess.Popen(
                    command, shell=action == "run_command",
                    executable="/bin/sh" if action == "run_command" else None,
                    cwd=self.root, env=env,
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
                result = {"ok": process.returncode == 0, "exit_code": process.returncode,
                          "stdout": clip(stdout), "stderr": clip(stderr)}
                if candidate_hash is not None:
                    if process.returncode == 0 and "declaration uses 'sorry'" in stdout:
                        result["ok"] = False
                        result["error"] = "Lean compiled, but Candidate.lean contains forbidden sorry."
                    self._candidate_checks[candidate_hash] = result
                return result
            if action == "check":
                if args:
                    raise ValueError("check takes no arguments")
                if self.candidate_check:
                    return self.execute("check_candidate", {})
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
