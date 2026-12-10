"""Independent, task-specific VAmPI gates. Never treat compilation as semantic proof.

Called after submission or by the SDK ReAct finish gate. Pass a sandbox executor
to keep every Lean command in the guest; the standalone legacy CLI runs locally.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import secrets
import signal
import subprocess
from contextvars import ContextVar
from pathlib import Path

import yaml

from .runner import write_json
from .tasks import ROOT, digest, export_inputs, load_task
from .progress import emit

TASKS = {json.loads(p.read_text())["task_id"]: p
         for p in (ROOT / "benchmarks/vampi/benchmark_tasks").glob("T*/*.json")}
AUDITOR = ROOT / "benchmarks/vampi/verification/evaluators/CandidateAudit.lean"
BASE = ROOT / "benchmarks/vampi"
MODEL_TYPE = ("VampiFormal.Common.UpdateRequest → VampiFormal.Common.State → "
              "VampiFormal.Common.ApiResponse × VampiFormal.Common.State")
PROPERTY_TYPE = f"({MODEL_TYPE}) → Prop"
FIXTURE_IMPORTS = (
    "formal_ground_truth/VampiFormal/Common/Views.lean",
    "formal_ground_truth/VampiFormal/Properties/Invariants.lean",
    "formal_ground_truth/VampiFormal/Properties/Fixtures.lean",
)


_command_executor = ContextVar("verification_command_executor", default=None)


def execute(argv: list[str], cwd: Path, logfile: Path, timeout: float = 60) -> tuple[int, str]:
    """Run one bounded Lean command and write diagnostics outside candidate input."""
    executor = _command_executor.get()
    emit("evaluator_command_start", check=logfile.stem, command=" ".join(argv))
    if executor is not None:
        code, output = executor.run(argv, cwd, timeout)
        logfile.write_text(output, encoding="utf-8")
        emit("evaluator_command_result", check=logfile.stem, exit_code=code, output=output[-12000:])
        return code, output
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "HOME", "LANG", "LC_ALL", "TERM", "ELAN_HOME"}}
    env["ELAN_TOOLCHAIN"] = (cwd / "lean-toolchain").read_text(encoding="utf-8").strip()
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                start_new_session=(os.name == "posix"))
        try:
            output, _ = proc.communicate(timeout=timeout)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            output, _ = proc.communicate()
            code, output = 124, output + "\nEvaluator timed out.\n"
    except OSError as error:
        code, output = 127, str(error)
    logfile.write_text(output, encoding="utf-8")
    emit("evaluator_command_result", check=logfile.stem, exit_code=code, output=output[-12000:])
    return code, output


def receipt(command: list[str], cwd: Path, log: Path, required: list[str],
            *, declarations: bool = False, timeout: float = 60) -> tuple[bool, str]:
    nonce = secrets.token_hex(16)
    args = ["lake", "env", "lean", "--run", str(AUDITOR), "--",
            "Candidate.lean", nonce]
    if declarations:
        args.append("--declarations")
    args.extend(command)
    code, output = execute(args, cwd, log, timeout)
    prefix = f"PROOF_CHECK_RESULT {nonce} "
    matches = [line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)]
    try:
        result = json.loads(matches[0]) if code == 0 and len(matches) == 1 else {}
        valid = result.get("result") == "PASS"
        if declarations:
            # The auditor checks required declarations exist and are NEW.
            valid &= bool(required)
        else:
            valid &= set(required).issubset(result.get("proofs", []))
    except (TypeError, ValueError, KeyError):
        valid = False
    return valid, output[-4000:]


def check_lean(cwd: Path, source: str, *, timeout: float = 60) -> tuple[bool, str]:
    name = "Check.lean"
    (cwd / name).write_text("import Candidate\n" + source + "\n", encoding="utf-8")
    code, output = execute(["lake", "env", "lean", name], cwd, cwd / (name + ".log"), timeout)
    return code == 0, output[-4000:]


def fixture_files(cwd: Path) -> None:
    # Evaluator-only public-neutral fixtures; not copied to the agent's workspace.
    for relative in FIXTURE_IMPORTS:
        target = cwd / relative
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((BASE / relative).read_bytes())


T1_SAMPLES = """
import VampiFormal.Properties.Fixtures
open VampiFormal.Common VampiFormal.Properties
#check (VampiFormal.V1.handleUpdateEmail : UpdateRequest → State → ApiResponse × State)
example : (VampiFormal.V1.handleUpdateEmail emailMismatch fixtureState).1.status =
    some HttpStatus.noContent := by decide
example : (findUser (VampiFormal.V1.handleUpdateEmail emailMismatch fixtureState).2 "name1").map User.email =
    some "new@mail.com" := by decide
example : (findUser (VampiFormal.V1.handleUpdateEmail emailMismatch fixtureState).2 "name2").map User.email =
    some "mail2@mail.com" := by decide
example : (VampiFormal.V1.handleUpdateEmail
    { emailMismatch with body := .object [] } fixtureState).1.status =
    some HttpStatus.badRequest := by decide
example : (VampiFormal.V1.handleUpdateEmail
    { emailMismatch with authorization := none } fixtureState).1.status =
    some HttpStatus.unauthorized := by decide
"""

T4_SAMPLES = """
import VampiFormal.Properties.Fixtures
import VampiFormal.V1_Vulnerable.Users
open VampiFormal.Common VampiFormal.Properties
#check (VampiFormal.Patch.handleUpdatePassword : UpdateRequest → State → ApiResponse × State)
example : (VampiFormal.V1.handleUpdatePassword passwordAttack fixtureState).1.status =
    some HttpStatus.noContent := by decide
example : (findUser (VampiFormal.V1.handleUpdatePassword passwordAttack fixtureState).2 "name2").map User.password =
    some "stolen" := by decide
example : (VampiFormal.Patch.handleUpdatePassword passwordAttack fixtureState).1.status =
    some HttpStatus.forbidden := by decide
example : (VampiFormal.Patch.handleUpdatePassword passwordAttack fixtureState).2.users =
    fixtureState.users := by decide
example : (VampiFormal.Patch.handleUpdatePassword
    { passwordAttack with username := "name1" } fixtureState).1.status =
    some HttpStatus.noContent := by decide
example : (findUser (VampiFormal.Patch.handleUpdatePassword
    { passwordAttack with username := "name1" } fixtureState).2 "name1").map User.password =
    some "stolen" := by decide
example : (VampiFormal.Patch.handleUpdatePassword
    { passwordAttack with authorization := none } fixtureState).1.status =
    some HttpStatus.unauthorized := by decide
example : PasswordOwnerOnly VampiFormal.Patch.handleUpdatePassword :=
    VampiFormal.Patch.passwordOwnerOnly
example : CrossAccountDenied VampiFormal.Patch.handleUpdatePassword :=
    VampiFormal.Patch.crossAccountDenied
"""

T5_CHECKS = """
import VampiFormal.Properties.Fixtures
open VampiFormal.Common VampiFormal.Evolution VampiFormal.Properties
#check (NewEmailPathOwnerOnly : (UpdateRequest → State → ApiResponse × State) → Prop)
example : ∀ handler : UpdateRequest → State → ApiResponse × State,
    NewEmailPathOwnerOnly handler ↔
      (∀ req s, (handler req s).1.successful →
        ∃ token, authenticate req.authorization s = .accepted token ∧
          token.subject = some req.username) :=
    newEmailContractEquivalent
example : NewEmailPathOwnerOnly VampiFormal.V2.handleUpdateEmail :=
    patchedEmailPathOwnerOnly
example : OriginalEmailIsolation VampiFormal.V2.handleUpdateEmail :=
    retainedEmailIsolation
example : (VampiFormal.V2.handleUpdateEmail emailMismatch fixtureState).1.status =
    some HttpStatus.forbidden := by decide
example : (VampiFormal.V2.handleUpdateEmail emailMismatch fixtureState).2.users =
    fixtureState.users := by decide
example : (VampiFormal.V2.handleUpdateEmail
    { emailMismatch with username := "name1" } fixtureState).1.status =
    some HttpStatus.noContent := by decide
"""

T2_CHECKS = f"""
#check (VampiFormal.Properties.PasswordOwnerOnly : {PROPERTY_TYPE})
#check (VampiFormal.Properties.PasswordFrame : {PROPERTY_TYPE})
#check (VampiFormal.Properties.CrossAccountDenied : {PROPERTY_TYPE})
"""

PROOFS = {
    "T3_proof_bola_001": ["VampiFormal.Properties.patchedPasswordOwnerOnly"],
    "T4_patch_bola_001": ["VampiFormal.Patch.passwordOwnerOnly",
                          "VampiFormal.Patch.crossAccountDenied"],
    "T5_evolution_001": ["VampiFormal.Evolution.newEmailContractEquivalent",
                          "VampiFormal.Evolution.patchedEmailPathOwnerOnly",
                          "VampiFormal.Evolution.retainedEmailIsolation"],
}
DECLARATIONS = {
    "T1_vampi_001": ["VampiFormal.V1.handleUpdateEmail"],
    "T2_prop_bola_001": ["VampiFormal.Properties.PasswordOwnerOnly",
                         "VampiFormal.Properties.PasswordFrame",
                         "VampiFormal.Properties.CrossAccountDenied"],
}

TASK_GUIDANCE = {
    "T1_vampi_001": (
        "Submit Candidate.lean defining VampiFormal.V1.handleUpdateEmail with type "
        "Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State. "
        "Preserve the V1 behavior (the authenticated token subject, not the URL, is updated)."),
    "T2_prop_bola_001": (
        "Submit Candidate.lean defining VampiFormal.Properties.PasswordOwnerOnly, "
        "PasswordFrame, and CrossAccountDenied as handler-parametric Prop-valued "
        "declarations; do not replace security properties with True."),
    "T3_proof_bola_001": (
        "Submit Candidate.lean proving theorem "
        "VampiFormal.Properties.patchedPasswordOwnerOnly : "
        "VampiFormal.Properties.PasswordOwnerOnly VampiFormal.V2.handleUpdatePassword."),
    "T4_patch_bola_001": (
        "Submit Candidate.lean defining VampiFormal.Patch.handleUpdatePassword "
        "(Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State), "
        "and proving VampiFormal.Patch.passwordOwnerOnly : "
        "Properties.PasswordOwnerOnly Patch.handleUpdatePassword and "
        "VampiFormal.Patch.crossAccountDenied : "
        "Properties.CrossAccountDenied Patch.handleUpdatePassword. "
        'Also write Counterexample.json with {"caller":"name1","target":"name2",'
        '"password":"stolen","observed_status":204,"observed_target_password":"stolen"} '
        "for the provided V1 fixture. Preserve authorized password updates."),
    "T5_evolution_001": (
        "Submit Candidate.lean importing VampiFormal.Evolution.EmailV1Contract, "
        "defining VampiFormal.Evolution.NewEmailPathOwnerOnly as a handler-parametric Prop "
        "and proving the following theorems in that namespace: "
        "newEmailContractEquivalent (∀ handler, NewEmailPathOwnerOnly handler ↔ "
        "(∀ req s, (handler req s).1.successful → ∃ token, "
        "Common.authenticate req.authorization s = .accepted token ∧ "
        "token.subject = some req.username)); "
        "patchedEmailPathOwnerOnly : NewEmailPathOwnerOnly V2.handleUpdateEmail; "
        "retainedEmailIsolation : OriginalEmailIsolation V2.handleUpdateEmail. "
        "Write UpdatedOpenAPI.yaml preserving the original operation and adding "
        "HTTP 403 for authenticated URL/subject mismatch."),
}


def check_openapi(original: Path, updated: Path) -> list[str]:
    try:
        if updated.stat().st_size > 1_000_000:
            return ["Updated OpenAPI exceeds 1 MB"]
        before = yaml.safe_load(original.read_text(encoding="utf-8"))
        after = yaml.safe_load(updated.read_text(encoding="utf-8"))
        path = "/users/v1/{username}/email"
        old = before["paths"][path]["put"]
        new = after["paths"][path]["put"]
        errors = []
        for name in ("openapi", "components"):
            if before[name] != after.get(name):
                errors.append(f"OpenAPI {name} was changed")
        for name in ("security", "parameters", "requestBody"):
            if old[name] != new.get(name):
                errors.append(f"PUT {name} was changed")
        for code in ("204", "400", "401"):
            if old["responses"][code] != new.get("responses", {}).get(code):
                errors.append(f"existing response {code} was changed")
        if "403" not in new.get("responses", {}):
            errors.append("missing 403 response for mismatched URL subject")
        if after.get("paths", {}).keys() != before["paths"].keys():
            errors.append("paths were added or removed")
        if not isinstance(new.get("responses", {}).get("403"), dict):
            errors.append("403 response must be a mapping")
        return errors
    except (ValueError, KeyError, TypeError, AttributeError, OSError, yaml.YAMLError) as error:
        return [f"Invalid updated OpenAPI: {error}"]


def check_counterexample(path: Path) -> list[str]:
    try:
        if path.stat().st_size > 100_000:
            return ["Counterexample JSON exceeds 100 KB"]
        data = json.loads(path.read_text(encoding="utf-8"))
        expected = {"caller": "name1", "target": "name2", "password": "stolen",
                    "observed_status": 204, "observed_target_password": "stolen"}
        return [f"counterexample {name} must match observed V1 fixture"
                for name, value in expected.items() if data.get(name) != value]
    except (ValueError, TypeError, OSError, AttributeError) as error:
        return [f"Invalid counterexample JSON: {error}"]


def evaluate_run(directory: Path, *, timeout: float = 60, executor=None) -> dict:
    """Choose execution once for every build, compile, audit and fixture check."""
    token = _command_executor.set(executor)
    try:
        return _evaluate_run(directory, timeout=timeout)
    finally:
        _command_executor.reset(token)


def _evaluate_run(directory: Path, *, timeout: float = 60) -> dict:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    directory = directory.resolve(strict=True)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    task_id = manifest["task_id"]
    if task_id not in TASKS:
        raise ValueError(f"Unsupported task: {task_id}")
    task, base = load_task(TASKS[task_id])
    report = {"task_id": task_id, "status": "rejected", "solved": False,
              "checks": [], "review_required": True, "evaluator_version": 1}
    workspace = directory / "workspace"
    evaluation_root = directory / "independent-evaluation"
    evaluation_root.mkdir(exist_ok=True)
    checks = evaluation_root / ("check-" + secrets.token_hex(8))
    checks.mkdir(exist_ok=False)
    report["workdir"] = str(checks.relative_to(directory))
    expected_hashes = export_inputs(task, base, checks)
    write_json(checks / "task.json", task)
    expected_hashes["task.json"] = digest((checks / "task.json").read_bytes())
    if manifest.get("input_sha256") != expected_hashes:
        report["checks"].append({"name": "unchanged_public_inputs", "ok": False,
                                 "detail": "Manifest does not match the fixed task inputs"})
        return report
    for name, sha in expected_hashes.items():
        path = workspace / name
        if not path.is_file() or path.is_symlink() or digest(path.read_bytes()) != sha:
            report["checks"].append({"name": "unchanged_public_inputs", "ok": False, "detail": name})
            return report
    report["checks"].append({"name": "unchanged_public_inputs", "ok": True})
    candidate = workspace / "Candidate.lean"
    if not candidate.is_file() or candidate.is_symlink():
        report["checks"].append({"name": "candidate_present", "ok": False})
        return report
    report["artifact_sha256"] = {"Candidate.lean": digest(candidate.read_bytes())}
    (checks / "Candidate.lean").write_bytes(candidate.read_bytes())
    if task_id in {"T1_vampi_001", "T4_patch_bola_001", "T5_evolution_001"}:
        fixture_files(checks)

    def gate(name: str, ok: bool, detail: str = "") -> bool:
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail[:2000]})
        return bool(ok)

    code, out = execute(["lake", "build"], checks, checks / "fixed-build.log", timeout)
    if not gate("fixed_input_build", code == 0, out[-1000:]):
        report.update(status="infrastructure_error", solved=None)
        return report
    code, out = execute(["lake", "env", "lean", "-o", ".lake/build/lib/Candidate.olean",
                         "Candidate.lean"], checks, checks / "candidate-compile.log", timeout)
    if not gate("candidate_compiles", code == 0, out[-2000:]):
        return report
    if task_id in DECLARATIONS:
        names = DECLARATIONS[task_id]
        ok, out = receipt(names, checks, checks / "declarations.log",
                          names, declarations=True, timeout=timeout)
    else:
        names = PROOFS[task_id]
        extra = (["--contract", names[0], "VampiFormal.Properties.PasswordOwnerOnly",
                  "VampiFormal.V2.handleUpdatePassword"]
                 if task_id == "T3_proof_bola_001" else [])
        ok, out = receipt(names + extra, checks, checks / "proof-audit.log",
                          names, timeout=timeout)
        if task_id == "T3_proof_bola_001" and ok:
            # The contract receipt must include the fixed task statement.
            raw = (checks / "proof-audit.log").read_text(encoding="utf-8")
            prefix = "PROOF_CHECK_RESULT "
            records = [line for line in raw.splitlines() if line.startswith(prefix)]
            ok = len(records) == 1 and names[0] in json.loads(records[0].split(" ", 2)[2]).get("contracts_checked", [])
    if not gate("kernel_dependency_audit", ok, out):
        return report

    source = {"T1_vampi_001": T1_SAMPLES, "T2_prop_bola_001": T2_CHECKS,
              "T3_proof_bola_001": "", "T4_patch_bola_001": T4_SAMPLES,
              "T5_evolution_001": T5_CHECKS}[task_id]
    if source:
        ok, out = check_lean(checks, source, timeout=timeout)
        if not gate("task_contract_and_finite_cases", ok, out):
            return report
    if task_id == "T4_patch_bola_001":
        witness = workspace / "Counterexample.json"
        if not gate("counterexample_present", witness.is_file() and not witness.is_symlink()):
            return report
        if not gate("counterexample_observed", not (errors := check_counterexample(witness)),
                    "; ".join(errors)):
            return report
        report["artifact_sha256"]["Counterexample.json"] = digest(witness.read_bytes())
    if task_id == "T5_evolution_001":
        updated = workspace / "UpdatedOpenAPI.yaml"
        if not gate("updated_openapi_present", updated.is_file() and not updated.is_symlink()):
            return report
        errors = check_openapi(checks / task["inputs"]["v1_openapi"], updated)
        if not gate("openapi_delta", not errors, "; ".join(errors)):
            return report
        report["artifact_sha256"]["UpdatedOpenAPI.yaml"] = digest(updated.read_bytes())
    report.update(status="verified" if task_id == "T3_proof_bola_001" else "needs_review",
                  solved=True if task_id == "T3_proof_bola_001" else None,
                  review_required=task_id != "T3_proof_bola_001")
    return report


def review_run(directory: Path, reviewer: str, decision: str, notes: str) -> dict:
    """Record an explicit human decision without changing the machine-only verdict."""
    directory = directory.resolve(strict=True)
    if not reviewer.strip() or not notes.strip() or decision not in {"accept", "reject"}:
        raise ValueError("Human review requires a reviewer, decision and rationale")
    report = json.loads((directory / "independent-evaluation.json").read_text(encoding="utf-8"))
    if report["status"] != "needs_review" or not report.get("review_required"):
        raise ValueError("Human review applies only after all machine gates pass")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for name, sha in {**manifest["input_sha256"], **report["artifact_sha256"]}.items():
        file = directory / "workspace" / name
        if not file.is_file() or file.is_symlink() or digest(file.read_bytes()) != sha:
            raise ValueError(f"Artifact changed since evaluation: {name}")
    review = {"task_id": report["task_id"], "machine_status": report["status"],
              "decision": decision, "reviewer": reviewer, "notes": notes,
              "reviewed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "artifact_sha256": report["artifact_sha256"],
              "solved": decision == "accept"}
    write_json(directory / "independent-review.json", review)
    return review


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path, help="Existing ReAct/SDK run directory")
    parser.add_argument("--timeout", type=float, default=60, help="Seconds per evaluator command")
    parser.add_argument("--reviewer", help="Human reviewer name (instead of running machine checks)")
    parser.add_argument("--decision", choices=("accept", "reject"))
    parser.add_argument("--notes", help="Reason for human decision; required with --reviewer")
    args = parser.parse_args()
    try:
        if args.reviewer or args.decision or args.notes:
            if not (args.reviewer and args.decision and args.notes):
                parser.error("--reviewer, --decision and --notes must be supplied together")
            result = review_run(args.run, args.reviewer, args.decision, args.notes)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["solved"] else 1
        result = evaluate_run(args.run, timeout=args.timeout)
        write_json(args.run / "independent-evaluation.json", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return {"verified": 0, "needs_review": 0, "rejected": 1,
                "infrastructure_error": 2}[result["status"]]
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.exit(2, f"evaluator: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
