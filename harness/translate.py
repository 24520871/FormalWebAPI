"""Minimal VAmPI translation: one prompt -> Lean declaration -> `lake` check -> bounded repair.

No exploration, no workspace export, no independent grading: a separate verifier judges the result.

Per endpoint (a T1 task file gives the inputs and the declaration to write):
  1. Build ONE prompt: raw Python handler + its dependency sources + OpenAPI slice + DB schema + the
     shared Lean library (Basic/Security/State).
  2. The model writes the full `def <handler>` declaration, without imports/namespace;
      this script adds the header and the closing `end`.
  3. `lake env lean Impl.lean` (repo root) type-checks the file. Success also requires
      no forbidden keywords and the task's exact entry-point signature.
  4. Otherwise send the errors back with the previous answer (history is NOT accumulated: system + task +
     last answer + its errors), at most --repairs times.

Usage (repo root; Windows: set PYTHONUTF8=1):
  python -m harness.translate --config harness/config.yaml [--only home,user_me] [--repairs 4]
  python -m harness.translate --only home --instruction-file harness/prompts/translate_one_endpoint.md
Output: <out>/run-<UTC>-<id>/<endpoint>/{Impl.lean,log.json,rounds/} and run summary.jsonl.
An instruction file requires explicit --only endpoints; the harness still supplies the Lean header/footer.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import warnings
from pathlib import Path

from .config import load_settings
from .llm_client import ChatClient, EmptyContentError, MalformedCompletionError
from .tasks import ROOT

BASE = ROOT / "benchmarks/vampi"
TASK_DIR = BASE / "benchmark_tasks/T1_formalization"
COMMON = ["Basic", "Security", "State"]
HEADER = ("import VampiFormal.Common.Basic\nimport VampiFormal.Common.Security\n"
          "import VampiFormal.Common.State\n\nnamespace VampiFormal.V1\nopen VampiFormal.Common\n\n")
FOOTER = "\nend VampiFormal.V1\n"
TRANSIENT = re.compile(r"WinError 1005|WinError 10060|timed out|HTTP (?:429|5\d\d)|Connection|Remote end closed|EOF", re.I)
FORBIDDEN = re.compile(r"(?<![\w'.])(sorry|admit|axiom|partial|unsafe|opaque)(?![\w'])")
NOT_CODE = re.compile(r'"(?:\\.|[^"\\])*"|--[^\n]*|/-.*?-/', re.S)    # strings and comments

SYSTEM = f"""You translate one raw Python (Flask) handler into an executable Lean 4 model, faithfully, including its bugs and vulnerabilities (configuration vulnerable=1, tokentimetolive=60). Do not fix the code.
The file header and the closing `end` are generated; you write ONLY the full `def` declaration: no `import`, `namespace` or `end` lines. The header is:
```lean
{HEADER}```
Rules: pure, total Lean 4 (v4.15, core only, no Mathlib); no `sorry`, `admit`, `axiom`, `partial`, `unsafe`, `opaque`; reuse the provided types and helpers (ApiResponse, State, authenticate, errorResponse, jsonResponse, findBook, ...) instead of inventing new ones; write no properties or theorems.
Output only the complete `def` declaration in one ```lean block."""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_tasks() -> dict[str, dict]:
    tasks = {}
    for path in sorted(TASK_DIR.glob("task_vampi_001.json")) + sorted(TASK_DIR.glob("task_translate_*.json")):
        task = json.loads(read(path))
        tasks[task["endpoint"]] = task
    return tasks


def interface(task: dict) -> tuple[str, str]:
    """(fully qualified declaration, signature) that the translation must define: the entry point."""
    validate_task(task)
    return task["expected_output"]["declarations"][0], task["expected_output"]["signature"]


def interface_check(impl: Path, task: dict, timeout: float) -> tuple[bool, str]:
    """Type-check `declaration : signature` against the translated file, without changing it."""
    declaration, signature = interface(task)
    probe = impl.with_name("Interface.lean")
    probe.write_text(read(impl) + f"\nnamespace VampiFormal.V1\nopen VampiFormal.Common\n"
                     f"example : {signature} := {declaration}\nend VampiFormal.V1\n", encoding="utf-8")
    try:
        return lean_check(probe, timeout)
    finally:
        probe.unlink(missing_ok=True)


def validate_task(task: dict) -> None:
    output = task.get("expected_output", {})
    declarations = output.get("declarations", [])
    if (not isinstance(declarations, list) or len(declarations) != 1
            or not isinstance(declarations[0], str)
            or not re.fullmatch(r"VampiFormal\.V1\.[A-Za-z_][A-Za-z_0-9]*", declarations[0])
            or not isinstance(output.get("signature"), str) or not output["signature"].strip()):
        raise ValueError(f"endpoint {task.get('endpoint')!r} needs a translation task with "
                         "a VampiFormal.V1 declaration and signature")


def handler_from_raw(provenance: dict, processed: Path) -> str:
    """Extract the exact Python function and imports from the recorded raw source."""
    source = read(BASE / provenance["source"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    matches = [node for node in tree.body if isinstance(node, ast.FunctionDef)
               and node.name == provenance["function"]]
    if len(matches) != 1:
        raise ValueError(f"raw handler {provenance['function']!r} not found exactly once")
    node = matches[0]
    if [node.lineno, node.end_lineno] != provenance["source_lines"]:
        raise ValueError("raw handler lines do not match provenance")
    imports = [ast.get_source_segment(source, item) for item in tree.body
               if isinstance(item, (ast.Import, ast.ImportFrom))]
    extracted = "\n".join(imports) + "\n\n\n" + "\n".join(
        source.splitlines()[node.lineno - 1:node.end_lineno]) + "\n"
    if extracted != read(processed):
        raise ValueError("processed handler differs from raw source; refusing to translate")
    return extracted


def build_prompt(task: dict, instructions: str = "", raw_handler: bool = False) -> str:
    inputs = task["inputs"]
    provenance = json.loads(read(BASE / inputs["provenance"]))
    declaration, signature = interface(task)
    name = declaration.rsplit(".", 1)[1]
    parts = [f"# Write `def {name} : {signature}`  (endpoint {task['endpoint']})",
             f"# Requirement\n{task['natural_language_requirement']}",
             f"# Handler (handler.py)\n```python\n"
             f"{handler_from_raw(provenance, BASE / inputs['source_code']) if raw_handler else read(BASE / inputs['source_code'])}"
             "\n```",
             "# Source it depends on\n" + "\n".join(
                 f"### {d}\n```python\n{read(BASE / d)}\n```" for d in provenance.get("dependencies", [])),
             f"# OpenAPI slice\n```yaml\n{read(BASE / inputs['openapi_spec'])}\n```",
             f"# Database schema\n```json\n{read(BASE / inputs['database_schema'])}\n```",
             "# Shared Lean library\n" + "\n".join(
                 f"### Common/{n}.lean\n```lean\n{read(BASE / 'formal_ground_truth/VampiFormal/Common' / (n + '.lean'))}\n```"
                 for n in COMMON)]
    if instructions:
        parts.append("# Additional instructions for this endpoint\n" + instructions)
    return "\n\n".join(parts)


def ask(client: ChatClient, messages: list[dict], tries: int = 4) -> str:
    for attempt in range(1, tries + 1):
        try:
            return client.complete(messages, json_mode=False)
        except EmptyContentError:
            raise
        except RuntimeError as error:
            limit = min(tries, 2) if isinstance(error, MalformedCompletionError) else tries
            if attempt >= limit or not (isinstance(error, MalformedCompletionError)
                                        or TRANSIENT.search(str(error))):
                if isinstance(error, MalformedCompletionError):
                    raise MalformedCompletionError(f"{error} (attempts={attempt})") from None
                raise
            time.sleep(15 * attempt)
    raise AssertionError


def lean_check(path: Path, timeout: float) -> tuple[bool, str]:
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET"))}
    elan_home = Path(os.environ.get("ELAN_HOME", str(Path.home() / ".elan")))
    lake = shutil.which("lake") or str(elan_home / "bin/lake")
    if not Path(lake).is_file():
        return False, f"lake failed to run: executable not found (checked PATH and {elan_home / 'bin/lake'})"
    env["ELAN_HOME"] = str(elan_home)
    env["ELAN_TOOLCHAIN"] = (ROOT / "lean-toolchain").read_text(encoding="utf-8").strip()
    env["PATH"] = str(Path(lake).parent) + os.pathsep + env.get("PATH", os.defpath)
    try:
        done = subprocess.run([lake, "env", "lean", str(path)], cwd=ROOT, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"lake failed to run: {error}"
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def forbidden_words(body: str) -> list[str]:
    """Forbidden keywords used in the code of a Lean body (strings and comments do not count)."""
    return sorted(set(FORBIDDEN.findall(NOT_CODE.sub(" ", body))))


def extract_declaration(reply: str, name: str) -> str | None:
    """Accept a Lean fence (including unlabelled) or a bare def, never an explanation as code."""
    blocks = re.findall(r"```(?:lean|lean4)?[ \t]*\r?\n(.*?)```", reply, re.S | re.I)
    candidates = blocks if blocks else [reply.strip()] if re.match(r"^\s*def\s+", reply) else []
    declaration = re.compile(rf"^\s*def\s+{re.escape(name)}\b")
    for candidate in reversed(candidates):
        source = candidate.strip()
        if (declaration.match(source)
                and not re.search(r"(?m)^\s*(?:import|namespace|end)\b", source)
                and len(re.findall(r"(?m)^\s*def\s+", source)) == 1):
            return source
    return None


def translate(client: ChatClient, task: dict, out: Path, repairs: int, timeout: float,
              instructions: str = "", raw_handler: bool = False,
              context: list[dict] | None = None) -> dict:
    """`context` is retained across repair rounds for harness.verify feedback."""
    out.mkdir(parents=True, exist_ok=False)
    (out / "rounds").mkdir()
    system = {"role": "system", "content": SYSTEM}
    user = {"role": "user", "content": build_prompt(task, instructions, raw_handler)}
    prompt_sha256 = hashlib.sha256((SYSTEM + "\n" + user["content"]).encode("utf-8")).hexdigest()
    base = [system, user, *(context or [])]
    messages, rounds, ok = base, [], False
    offset = HEADER.count("\n")
    name = task["expected_output"]["declarations"][0].rsplit(".", 1)[1]
    for number in range(repairs + 1):
        row = {"round": number}
        started = time.monotonic()
        try:
            reply = ask(client, messages)
        except RuntimeError as error:               # includes EmptyContentError
            row["error"] = str(error)[:500]
            rounds.append(row)
            if number == repairs or not isinstance(error, EmptyContentError):
                break
            messages = [*base, {"role": "user", "content": f"{error}. Answer with the complete Lean def declaration only, think less."}]
            continue
        row.update(seconds=round(time.monotonic() - started), meta=getattr(client, "last_meta", None))
        declaration = extract_declaration(reply, name)
        if declaration is not None:
            source = HEADER + declaration + FOOTER
            snapshot = out / "rounds" / f"round-{number:03d}.lean"
            snapshot.write_text(source, encoding="utf-8")
            row["source_file"] = snapshot.relative_to(out).as_posix()
            (out / "Impl.lean").write_text(source, encoding="utf-8")
            lake_ok, errors = lean_check(out / "Impl.lean", timeout)
            banned = forbidden_words(declaration)
            interface_ok, interface_errors = interface_check(out / "Impl.lean", task, timeout) if lake_ok and not banned else (False, "")
            ok = lake_ok and not banned and interface_ok
            row.update(lake_ok=lake_ok, forbidden=banned, interface_ok=interface_ok,
                       errors=errors[:3000], interface_errors=interface_errors[:2000])
            if errors.startswith("lake failed to run:"):
                row["error"] = "compiler infrastructure unavailable; no model repair attempted"
                rounds.append(row)
                break
            feedback = ""
            if not lake_ok:
                feedback += (f"lake errors (line numbers are of the full file; your declaration starts at line {offset + 1}):\n"
                             + errors[:4000] + "\n")
            if banned:
                feedback += f"Forbidden keyword(s): {', '.join(banned)}. Write complete definitions without them.\n"
            if lake_ok and not interface_ok and not banned:
                entry, signature = interface(task)
                feedback += (f"`{entry}` must exist with exactly the type `{signature}`:\n"
                             + interface_errors[-2000:] + "\n")
            feedback += "Return the full corrected def declaration in one ```lean block, without the header."
        else:
            feedback = "No ```lean block found. Return the def declaration in one ```lean block."
            row["error"] = "no lean block"
        rounds.append(row)
        if ok:
            break
        messages = [*base, {"role": "assistant", "content": reply}, {"role": "user", "content": feedback}]
    usage = [(r.get("meta") or {}).get("usage") or {} for r in rounds]
    result = {"endpoint": task["endpoint"], "declaration": task["expected_output"]["declarations"][0],
              "model": client.model, "ok": ok, "rounds": len(rounds),
              "source_mode": "raw" if raw_handler else "processed",
              "prompt_sha256": prompt_sha256,
              "prompt_tokens": sum(u.get("prompt_tokens", 0) for u in usage),
              "completion_tokens": sum(u.get("completion_tokens", 0) for u in usage)}
    (out / "log.json").write_text(json.dumps({**result, "attempts": rounds}, indent=1, ensure_ascii=False),
                                  encoding="utf-8")
    return result


def create_run_directory(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = root / f"run-{stamp}-{uuid.uuid4().hex[:8]}"
    directory.mkdir(exist_ok=False)
    return directory


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("harness/config.yaml"))
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--repairs", type=int, default=4, help="max repair rounds after the first answer")
    parser.add_argument("--timeout", type=float, default=300, help="seconds for one lake check")
    parser.add_argument("--instruction-file", type=Path,
                        help="extra instructions for selected endpoints; model returns a Lean def declaration")
    parser.add_argument("--check-tasks", action="store_true",
                        help="check selected task metadata and prompt inputs without an API key, model call, or run directory")
    parser.add_argument("--raw-handler", action="store_true",
                        help="extract handler directly from raw Python and verify it matches the processed slice")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_translate",
                        help="output root; each invocation gets a new run directory")
    args = parser.parse_args()
    instructions = ""
    if args.instruction_file:
        instructions = args.instruction_file.read_text(encoding="utf-8").strip()
        if not instructions or len(instructions) > 20_000:
            parser.error("--instruction-file must contain 1–20000 characters")
        if not args.only:
            parser.error("--instruction-file requires explicit --only endpoint(s)")
    tasks = load_tasks()
    wanted = list(dict.fromkeys(args.only.split(","))) if args.only else list(tasks)
    unknown = [e for e in wanted if e not in tasks]
    if unknown:
        raise SystemExit(f"unknown endpoint(s): {unknown}; available: {sorted(tasks)}")
    # Check every selected task before creating output or spending tokens on the first endpoint.
    for endpoint in wanted:
        try:
            build_prompt(tasks[endpoint], instructions, args.raw_handler)
        except (ValueError, KeyError, TypeError, OSError) as error:
            parser.error(f"invalid task for {endpoint}: {error}")
    if args.check_tasks:
        print(f"OK: {len(wanted)} endpoint task(s): {', '.join(wanted)}", flush=True)
        return 0
    settings = load_settings(args.config)
    key = os.environ.get(settings.endpoint.api_key_env)
    if not key:
        raise SystemExit(f"{settings.endpoint.api_key_env} is not set (put api_key in the config or export it)")
    client = ChatClient(settings.endpoint.base_url, settings.endpoint.model, key, temperature=0.2,
                        max_tokens=settings.budget.max_output_tokens, timeout=settings.budget.wall_seconds,
                        stream=settings.endpoint.model == "qwen4-35b-a3b-agx")
    output_root = args.out if args.out.is_absolute() else ROOT / args.out
    run_dir = create_run_directory(output_root)
    print(f"run directory: {run_dir}", flush=True)
    failed = False
    for endpoint in wanted:
        print(f"=== {endpoint}", flush=True)
        result = translate(client, tasks[endpoint], run_dir / endpoint, args.repairs,
                           args.timeout, instructions, args.raw_handler)
        with (run_dir / "summary.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**result, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
        print(json.dumps(result, ensure_ascii=False), flush=True)
        failed = failed or not result["ok"]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
