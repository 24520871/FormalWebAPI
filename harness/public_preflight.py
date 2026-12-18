"""Public T1 finish gate. No evaluator imports, private traces, or reference Lean code.

This is a small smoke check against the *published* task contract, not a
semantic grade. Run untrusted Lean only inside a sandbox after user approval.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable


DRIVER = """import Candidate
def checked : String → String := handle
def main (args : List String) : IO UInt32 := do
  match args with
  | [path] =>
    IO.println (checked (← IO.FS.readFile path))
    return 0
  | _ => return 1
"""

USERS = [
    {"id": 1, "username": "name1", "password": "pass1",
     "email": "mail1@mail.com", "admin": False},
    {"id": 2, "username": "name2", "password": "pass2",
     "email": "mail2@mail.com", "admin": False},
]
PUBLIC_CASES = (
    ("invalid body before authentication", {}, None, 400, USERS, False),
    ("valid body without authentication", {"email": "fresh@example.org"}, None,
     401, USERS, False),
    ("token subject, not URL target", {"email": "fresh@example.org"},
     "name1-token", 204,
     [{**USERS[0], "email": "fresh@example.org"}, USERS[1]], True),
)


def _run(argv: list[str], root: Path, deadline: float) -> tuple[bool, str]:
    remaining = min(45.0, deadline - time.monotonic())
    if remaining <= 0:
        return False, "Public check timed out."
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "LANG", "LC_ALL", "LEAN_PATH"}}
    env["HOME"] = str(root)
    env["ELAN_HOME"] = os.environ.get("ELAN_HOME", str(Path.home() / ".elan"))
    env["ELAN_TOOLCHAIN"] = (root / "lean-toolchain").read_text(encoding="utf-8").strip()
    try:
        proc = subprocess.Popen(argv, cwd=root, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            output, _ = proc.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            return False, "Public check timed out."
        return proc.returncode == 0, output[-1200:]
    except OSError as error:
        return False, f"Cannot start Lean: {type(error).__name__}"


def check_t1(root: Path, confirm: Callable[[str], bool],
             remaining: float | None) -> tuple[bool, str]:
    """Only disclose coarse PUBLIC check failures to the agent."""
    if not confirm("Run public T1 Lean smoke checks in this sandbox? [y/N] "):
        return False, "Public T1 check not approved; cannot finish."
    deadline = time.monotonic() + (remaining if remaining is not None else 180.0)
    (root / ".lake/build/lib").mkdir(parents=True, exist_ok=True)
    ok, diagnostic = _run(["lake", "env", "lean", "-o", ".lake/build/lib/Candidate.olean",
                           "Candidate.lean"], root, deadline)
    if not ok:
        return False, "Public T1 compile failed: " + diagnostic[-700:]
    with tempfile.TemporaryDirectory(prefix=".t1-public-", dir=root) as directory:
        temp = Path(directory)
        driver = temp / "Smoke.lean"
        driver.write_text(DRIVER, encoding="utf-8")
        for index, (name, body, auth, status, expected_users, success) in enumerate(PUBLIC_CASES):
            request = {"username": "name2", "body": body, "authorization": auth,
                       "users": USERS, "vulnerable": True}
            input_file = temp / f"request-{index}.json"
            input_file.write_text(json.dumps(request, sort_keys=True), encoding="utf-8")
            ok, output = _run(["lake", "env", "lean", "--run", str(driver),
                               str(input_file)], root, deadline)
            if not ok:
                return False, f"Public T1 {name}: Lean execution/type check failed: {output[-400:]}"
            try:
                response = json.loads(output.strip())
            except (ValueError, TypeError):
                return False, f"Public T1 {name}: handle must return one JSON object."
            if (not isinstance(response, dict)
                    or set(response) != {"status", "body", "users"}
                    or type(response["status"]) is not int
                    or not isinstance(response["users"], list)):
                return False, f"Public T1 {name}: expected status:int, body, users:list."
            if (response["status"] != status or response["users"] != expected_users
                    or (success and response["body"] is not None)):
                return False, f"Public T1 {name}: status/body or persistent users mismatch."
    return True, "Public T1 smoke checks passed; independent evaluation still required."
