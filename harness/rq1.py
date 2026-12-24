"""RQ1 pilot: independent VAmPI T3 evaluation and bounded submission repair.

Run with python -m harness.rq1 --config harness/config.qwen.yaml.
Only the password-ownership T3 seed currently has a task-specific evaluator.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import time
import uuid

from .config import load_settings
from .diagnostics import runtime_failure
from .runner import DeepSeekRunner, prepare, write_json
from .skills import NoSkills, StaticSkills
from .tasks import ROOT, digest, export_inputs, load_task

TASK = ROOT / "benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json"
SKILL = ROOT / "skills/webapi-lean-method/SKILL.md"
AUDITOR = ROOT / "benchmarks/vampi/verification/evaluators/CandidateAudit.lean"
TARGET = "VampiFormal.Properties.patchedPasswordOwnerOnly"
PROPERTY = "VampiFormal.Properties.PasswordOwnerOnly"
HANDLER = "VampiFormal.V2.handleUpdatePassword"


def command_log(command: list[str], workspace: Path, log: Path, timeout: float = 600) -> tuple[int, str]:
    """Bound evaluator subprocesses, including their descendants, and retain diagnostics."""
    try:
        process = subprocess.Popen(command, cwd=workspace, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            output, _ = process.communicate(timeout=timeout)
            code = process.returncode
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
            code, output = 124, output + "\nEvaluator command timed out.\n"
    except OSError as error:
        code, output = 127, str(error)
    log.write_text(output, encoding="utf-8")
    return code, output


def evaluate(directory: Path, candidate: str, round_index: int) -> dict:
    """Use fresh public inputs and a trusted frontend; never import reference proofs."""
    manifest = json.loads((directory / "manifest.json").read_text())
    checks = directory / "evaluation" / f"round-{round_index}"
    checks.mkdir(parents=True, exist_ok=False)
    task, base = load_task(TASK)
    export_inputs(task, base, checks)
    (checks / "Candidate.lean").write_text(candidate, encoding="utf-8")
    changed = [name for name, sha in manifest["input_sha256"].items()
               if not (directory / "workspace" / name).is_file()
               or digest((directory / "workspace" / name).read_bytes()) != sha]
    result = {"round": round_index, "solved": False, "compiled": False,
              "proof_checked": False, "statement_checked": False,
              "modified_inputs": changed, "infrastructure_error": False}
    if changed:
        result["feedback"] = "Provided inputs were modified: " + ", ".join(changed)
        return result
    code, output = command_log(["lake", "build"], checks, checks / "build.log")
    if code:
        result.update(infrastructure_error=True, feedback="Fixed input build failed:\n" + output[-6000:])
        return result
    code, output = command_log(["lake", "env", "lean", "Candidate.lean"], checks, checks / "compile.log")
    if code:
        result["feedback"] = "Candidate compilation failed:\n" + output[-6000:]
        return result
    result["compiled"] = True
    nonce = secrets.token_hex(16)
    code, output = command_log(
        ["lake", "env", "lean", "--run", str(AUDITOR), "--", "Candidate.lean", nonce,
         TARGET, "--contract", TARGET, PROPERTY, HANDLER], checks, checks / "audit.log")
    prefix = f"PROOF_CHECK_RESULT {nonce} "
    receipts = [line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)]
    if code == 0 and len(receipts) == 1:
        try:
            receipt = json.loads(receipts[0])
            accepted = (receipt.get("result") == "PASS" and TARGET in receipt.get("proofs", [])
                        and TARGET in receipt.get("contracts_checked", []))
        except (ValueError, TypeError):
            accepted = False
        if accepted:
            result.update(solved=True, proof_checked=True, statement_checked=True, feedback="PASS")
            return result
    result["feedback"] = "Proof/dependency/task-statement audit failed:\n" + output[-6000:]
    return result


def run_worker(directory: Path) -> int:
    """Same SDK/tool loop as normal runs, with independent checks between submissions."""
    from deepseek_harness import DeepSeekHarness

    manifest = json.loads((directory / "manifest.json").read_text())
    endpoint, budget = manifest["settings"]["endpoint"], manifest["settings"]["budget"]
    key = os.environ[endpoint["api_key_env"]]
    redact = lambda text: text.replace(key, "[REDACTED]")
    rounds = []
    event_count = 0
    failure = {}
    with (directory / "events.jsonl").open("w", encoding="utf-8") as events:
        def observe(notification):
            failure.update({name: redact(value) for name, value in runtime_failure(notification.payload).items()})
            events.write(redact(json.dumps({"method": notification.method, "payload": notification.payload}, ensure_ascii=False)) + "\n")
            events.flush()

        try:
            with DeepSeekHarness(
                dsh_home=str(directory / "dsh-home"), cwd=str(directory / "workspace"),
                runtime_cwd=str(directory / "workspace"), profile="sdk-minimal",
                provider="webapi-model", model=endpoint["model"], max_tokens=budget["max_output_tokens"],
                reasoning_effort=endpoint.get("reasoning_effort"),
                patches=(str(directory / "runtime.patch.yaml"),),
                initialize_timeout_seconds=min(30.0, budget["wall_seconds"]),
            ) as harness:
                session = harness.start_session(manifest["session_id"])
                prompt = (directory / "prompt.md").read_text()
                for round_index in range(manifest["rq1"]["max_repairs"] + 1):
                    failure.clear()
                    result = session.run(prompt, on_notification=observe)
                    event_count += len(result.events)
                    response = redact(result.final_response)
                    (directory / "response.md").write_text(response, encoding="utf-8")
                    (directory / f"response-{round_index}.md").write_text(response, encoding="utf-8")
                    blocks = re.findall(r"```lean\s*\n(.*?)```", response, flags=re.S)
                    if result.finish_reason != "completed":
                        write_json(directory / "worker-result.json", {
                            "status": "failed", "finish_reason": result.finish_reason,
                            "event_count": event_count, "error": response or f"Agent ended with {result.finish_reason}",
                            **failure, "has_submission": bool(blocks)})
                        return 0
                    if blocks:
                        candidate = blocks[-1].strip() + "\n"
                        (directory / "submission.lean").write_text(candidate, encoding="utf-8")
                        checked = evaluate(directory, candidate, round_index)
                    else:
                        checked = {"round": round_index, "solved": False, "compiled": False,
                                   "infrastructure_error": False, "feedback": "Missing final Lean code block."}
                    checked["feedback"] = redact(checked["feedback"])
                    rounds.append(checked)
                    write_json(directory / "evaluations.json", {"rounds": rounds})
                    if checked["solved"] or checked["infrastructure_error"]:
                        break
                    prompt = ("The independent evaluator rejected your submission. Preserve the original inputs, "
                              "model, and theorem statement. Repair Candidate.lean and return its full content "
                              "in one Lean code block.\n\n" + checked["feedback"])
            write_json(directory / "worker-result.json", {
                "status": "completed", "finish_reason": "completed", "event_count": event_count,
                "has_submission": (directory / "submission.lean").is_file(),
                "repair_rounds": len(rounds) - 1})
            return 0
        except Exception as error:
            print(redact(f"{type(error).__name__}: {error}"), flush=True)
            return 1


def score(rows: list[dict], attempts: int) -> list[dict]:
    """Report observed task-level Pass@k and pooled repairs of successful attempts."""
    scores = []
    for condition in ("none", "static"):
        group = [row for row in rows if row["skill_mode"] == condition]
        valid = len(group) == attempts and all(row["solved"] is not None for row in group)
        solved = [row for row in group if row["solved"] is True]
        scores.append({"condition": condition, "tasks": 1, "attempts": len(group), "k": attempts,
                       "pass_at_k": float(bool(solved)) if valid else None,
                       "solved_attempts": len(solved),
                       "mean_repairs_solved": sum(row["repair_rounds"] for row in solved) / len(solved) if solved else None,
                       "infrastructure_failures": sum(row["solved"] is None for row in group)})
    baseline = scores[0]["pass_at_k"]
    for item in scores:
        item["delta_percentage_points"] = (100 * (item["pass_at_k"] - baseline)
                                           if item["pass_at_k"] is not None and baseline is not None else None)
    scores.append({"condition": "skillnet", "pass_at_k": None, "delta_percentage_points": None,
                   "mean_repairs_solved": None, "reason": "Real SkillNet routing is not implemented."})
    return scores


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "harness/config.qwen.yaml")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--max-repairs", type=int, default=2)
    args = parser.parse_args()
    if args.attempts < 1 or args.max_repairs < 0:
        parser.error("--attempts must be positive and --max-repairs nonnegative")
    settings = load_settings(args.config)
    if not os.environ.get(settings.endpoint.api_key_env):
        parser.error(f"Set {settings.endpoint.api_key_env} before running the experiment")
    experiment = ROOT / "results/raw_outputs/rq1" / (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    experiment.mkdir(parents=True)
    rows = []
    started = time.monotonic()
    # Interleave conditions by attempt; every trajectory has fresh SDK state.
    for attempt in range(args.attempts):
        for provider in (NoSkills(), StaticSkills([SKILL])):
            run = prepare(TASK, settings, provider)
            run.manifest["rq1"] = {"max_repairs": args.max_repairs, "task": str(TASK.relative_to(ROOT)),
                                   "target": TARGET, "property": PROPERTY, "handler": HANDLER}
            write_json(run.directory / "manifest.json", run.manifest)
            print(json.dumps({"condition": provider.mode, "attempt": attempt + 1, "run": str(run.directory)}, ensure_ascii=False), flush=True)
            # Build only public dependencies before agent execution. Candidate.lean is checked separately.
            code, _ = command_log(["lake", "build"], run.workspace, run.directory / "prebuild.log")
            if code:
                raise RuntimeError(f"Public input build failed; inspect {run.directory / 'prebuild.log'}")
            execution = DeepSeekRunner().run(run, settings)
            evaluations = run.directory / "evaluations.json"
            rounds = json.loads(evaluations.read_text())["rounds"] if evaluations.is_file() else []
            infra = execution["status"] in {"failed", "interrupted"} or any(r["infrastructure_error"] for r in rounds)
            solved = None if infra else any(r["solved"] for r in rounds)
            if execution.get("modified_inputs"):
                solved = False
            successful = next((r for r in rounds if r["solved"]), None)
            row = {"model": settings.endpoint.model, "task_id": "T3_proof_bola_001", "skill_mode": provider.mode,
                   "attempt": attempt + 1, "directory": str(run.directory), "status": execution["status"],
                   "wall_seconds": execution["wall_seconds"], "solved": solved,
                   "repair_rounds": successful["round"] if successful else None,
                   "evaluated_submissions": len(rounds), "compiled": any(r["compiled"] for r in rounds)}
            rows.append(row)
            report = {"schema_version": 1, "scope": "Single public VAmPI T3 seed pilot; not the full benchmark",
                      "model": settings.endpoint.model, "max_repairs": args.max_repairs,
                      "repair_definition": "Independent-evaluator rejection followed by a new final submission in the same session",
                      "wall_budget_per_attempt": settings.budget.wall_seconds,
                      "max_output_tokens_per_request": settings.budget.max_output_tokens,
                      "elapsed_seconds": round(time.monotonic() - started, 3),
                      "rows": rows, "scores": score(rows, args.attempts)}
            write_json(experiment / "report.json", report)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    print(json.dumps({"report": str(experiment / "report.json"), "scores": report["scores"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
