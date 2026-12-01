"""Check candidate proofs with the shared Lean frontend and dependency audit.

Exit codes: 0 = accepted; 1 = rejected/compiler/tool/timeout failure; 2 = CLI usage.
This checks proof completeness/dependencies, not the intended task proposition
or reference-solution isolation. Execute arbitrary candidate code in a sandbox.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import secrets
import signal
import subprocess

WORKSPACE = Path(__file__).resolve().parents[4]
AUDITOR = Path(__file__).with_name("CandidateAudit.lean")


def verify_proof_file(
    file_path: Path, *, theorems: tuple[str, ...] = (), timeout: float = 60.0
) -> bool:
    """Accept only a successful Lean audit receipt for this invocation."""
    if not math.isfinite(timeout) or timeout <= 0:
        print("[Proof Checker] Timeout must be finite and positive")
        return False
    candidate = file_path.resolve()
    if not candidate.is_file():
        print(f"[Proof Checker] Candidate file not found: {candidate}")
        return False
    nonce = secrets.token_hex(16)
    command = ["lake", "env", "lean", "--run", str(AUDITOR), str(candidate), nonce, *theorems]
    print(f"[Proof Checker] Checking {candidate} with the shared Lean baseline")
    try:
        process = subprocess.Popen(
            command, cwd=WORKSPACE, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, start_new_session=(os.name == "posix"),
        )
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.communicate()
            print(f"[Proof Checker] FAIL: timed out after {timeout:g}s")
            return False
    except OSError as error:
        print(f"[Proof Checker] FAIL: could not run Lean: {error}")
        return False
    if output.strip():
        print(output.rstrip())
    if process.returncode:
        print("[Proof Checker] FAIL: Lean compilation or dependency audit rejected candidate")
        return False
    prefix = f"PROOF_CHECK_RESULT {nonce} "
    receipts = [line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)]
    if len(receipts) != 1:
        print("[Proof Checker] FAIL: missing or ambiguous completed-audit receipt")
        return False
    try:
        report = json.loads(receipts[0])
        valid = report["result"] == "PASS" and bool(report["proofs"])
    except (json.JSONDecodeError, KeyError, TypeError):
        valid = False
    if not valid:
        print("[Proof Checker] FAIL: invalid audit receipt")
        return False
    print(f"[Proof Checker] PASS: audited {len(report['proofs'])} new proof declarations (including generated lemmas)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="Lean source file containing candidate proofs")
    parser.add_argument("--theorem", action="append", default=[], help="Required fully-qualified candidate theorem; repeatable")
    parser.add_argument("--timeout", type=float, default=60.0, help="Maximum Lean process time in seconds (default: 60)")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    return 0 if verify_proof_file(
        args.candidate, theorems=tuple(args.theorem), timeout=args.timeout
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
