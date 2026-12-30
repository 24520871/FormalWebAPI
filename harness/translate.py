"""Minimal VAmPI translation: one prompt -> Lean body -> `lake` check -> feed errors back (bounded) -> done.

No exploration, no workspace export, no independent grading: a separate verifier judges the result.

Per endpoint (a T1 task file gives the inputs and the declaration to write):
  1. Build ONE prompt: raw Python handler + its dependency sources + OpenAPI slice + DB schema + the
     shared Lean library (Basic/Security/State).
  2. The model writes only the body of `def <handler>`; this script adds the header (imports, namespace)
     and the closing `end`.
  3. `lake env lean Impl.lean` (repo root) type-checks the file. Done when rc == 0, the body uses no
     forbidden keyword (Lean itself accepts `sorry` with a warning and `axiom` silently), AND the task's
     declaration exists with exactly the task's signature (checked in a separate file, Impl.lean unchanged).
  4. Otherwise send the errors back with the previous answer (history is NOT accumulated: system + task +
     last answer + its errors), at most --repairs times.

Usage (repo root; Windows: set PYTHONUTF8=1):
  python -m harness.translate --config harness/config.qwen.yaml [--only home,user_me] [--repairs 4]
Output: results/raw_outputs/vampi_translate/<endpoint>/{Impl.lean,log.json} and summary.jsonl.
Each round is kept in <endpoint>/attempts/<n>/: messages.json (exact request), reply.txt (raw answer), Impl.lean.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .config import load_settings
from .interfaces import Settings
from .llm_client import ChatClient, EmptyContentError
from .tasks import ROOT

BASE = ROOT / "benchmarks/vampi"
TASK_DIR = BASE / "benchmark_tasks/T1_formalization"
COMMON = ["Basic", "Security", "State"]
HEADER = ("import VampiFormal.Common.Basic\nimport VampiFormal.Common.Security\n"
          "import VampiFormal.Common.State\n\nnamespace VampiFormal.V1\nopen VampiFormal.Common\n\n")
FOOTER = "\nend VampiFormal.V1\n"
UPDATE_SIG = "Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State"  # task_vampi_001 has no `signature`
TRANSIENT = re.compile(r"WinError 1005|WinError 10060|timed out|HTTP (?:429|5\d\d)|Connection|Remote end closed|EOF|upstream|stream ended", re.I)
FORBIDDEN = re.compile(r"(?<![\w'.])(sorry|admit|axiom|partial|unsafe|opaque)(?![\w'])")
NOT_CODE = re.compile(r'"(?:\\.|[^"\\])*"|--[^\n]*|/-.*?-/', re.S)    # strings and comments

SYSTEM = f"""You translate one raw Python (Flask) handler into an executable Lean 4 model, faithfully, including its bugs and vulnerabilities (configuration vulnerable=1, tokentimetolive=60). Do not fix the code.
The file header and the closing `end` are generated; you write ONLY the body: no `import`, `namespace` or `end` lines. The header is:
```lean
{HEADER}```
Rules: pure, total Lean 4 (v4.15, core only, no Mathlib); no `sorry`, `admit`, `axiom`, `partial`, `unsafe`, `opaque`; reuse the provided types and helpers (ApiResponse, State, authenticate, errorResponse, jsonResponse, findBook, ...) instead of inventing new ones; write no properties or theorems.
Output only the body in one ```lean block."""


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
    return task["expected_output"]["declarations"][0], task["expected_output"].get("signature", UPDATE_SIG)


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


def build_prompt(task: dict) -> str:
    inputs = task["inputs"]
    provenance = json.loads(read(BASE / inputs["provenance"]))
    declaration, signature = interface(task)
    name = declaration.rsplit(".", 1)[1]
    parts = [f"# Write `def {name} : {signature}`  (endpoint {task['endpoint']})",
             f"# Handler (handler.py)\n```python\n{read(BASE / inputs['source_code'])}\n```",
             "# Source it depends on\n" + "\n".join(
                 f"### {d}\n```python\n{read(BASE / d)}\n```" for d in provenance.get("dependencies", [])),
             f"# OpenAPI slice\n```yaml\n{read(BASE / inputs['openapi_spec'])}\n```",
             f"# Database schema\n```json\n{read(BASE / inputs['database_schema'])}\n```",
             "# Shared Lean library\n" + "\n".join(
                 f"### Common/{n}.lean\n```lean\n{read(BASE / 'formal_ground_truth/VampiFormal/Common' / (n + '.lean'))}\n```"
                 for n in COMMON)]
    return "\n\n".join(parts)


PROTOCOL = "v1"
PROMPT_SOURCE = "harness/translate.py: SYSTEM + build_prompt(task)"


def initial_messages(task: dict) -> list[dict]:
    """The shared base prompt for one endpoint, before any method-specific feedback."""
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(task)}]


def messages_sha256(messages: list[dict]) -> str:
    payload = json.dumps(messages, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prompt_sha256(task: dict) -> str:
    return messages_sha256(initial_messages(task))


def prompt_meta(tasks: dict[str, dict], endpoints: list[str]) -> dict:
    """Shared prompt metadata written into every T1 method's manifest."""
    return {
        "protocol": PROTOCOL,
        "prompt_source": PROMPT_SOURCE,
        "system_sha256": hashlib.sha256(SYSTEM.encode("utf-8")).hexdigest(),
        "prompt_sha256": {endpoint: prompt_sha256(tasks[endpoint]) for endpoint in endpoints},
    }


def make_client(settings: Settings) -> ChatClient:
    """The client shared by every T1 method (translate, verify, repeat), so they call the model the same way."""
    key = os.environ.get(settings.endpoint.api_key_env)
    if not key:
        raise SystemExit(f"{settings.endpoint.api_key_env} is not set (put api_key in the config or export it)")
    return ChatClient(settings.endpoint.base_url, settings.endpoint.model, key, temperature=0.2,
                      max_tokens=settings.budget.max_output_tokens, timeout=settings.budget.wall_seconds,
                      stream=True, reasoning_effort=settings.endpoint.reasoning_effort)


def ask(client: ChatClient, messages: list[dict], tries: int = 4) -> str:
    for attempt in range(1, tries + 1):
        try:
            return client.complete(messages, json_mode=False)
        except EmptyContentError:
            raise
        except RuntimeError as error:
            if attempt == tries or not TRANSIENT.search(str(error)):
                raise
            time.sleep(15 * attempt)
    raise AssertionError


def lean_check(path: Path, timeout: float) -> tuple[bool, str]:
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET"))}
    try:
        done = subprocess.run(["lake", "env", "lean", str(path)], cwd=ROOT, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"lake failed to run: {error}"
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def forbidden_words(body: str) -> list[str]:
    """Forbidden keywords used in the code of a Lean body (strings and comments do not count)."""
    return sorted(set(FORBIDDEN.findall(NOT_CODE.sub(" ", body))))


def judge(impl: Path, body: str, task: dict, timeout: float) -> tuple[bool, dict, str]:
    """Compile, signature and keyword check of `impl`, whose body is `body`: (accepted, log fields, message to the model)."""
    lake_ok, errors = lean_check(impl, timeout)
    banned = forbidden_words(body)
    interface_ok, interface_errors = interface_check(impl, task, timeout) if lake_ok else (False, "")
    checks = {"lake_ok": lake_ok, "forbidden": banned, "interface_ok": interface_ok, "errors": errors[:3000],
              "interface_errors": interface_errors[:2000]}
    feedback, offset = "", HEADER.count("\n")
    if not lake_ok:
        feedback += (f"lake errors (line numbers are of the full file; your body starts at line {offset + 1}):\n"
                     + errors[:4000] + "\n")
    if banned:
        feedback += f"Forbidden keyword(s) in your body: {', '.join(banned)}. Write complete definitions without them.\n"
    if lake_ok and not interface_ok:
        declaration, signature = interface(task)
        feedback += (f"The file compiles, but `{declaration}` must exist with exactly the type `{signature}`:\n"
                     + interface_errors[-2000:] + "\n")
    feedback += "Return the full corrected body in one ```lean block, without the header."
    return lake_ok and not banned and interface_ok, checks, feedback


def translate(client: ChatClient, task: dict, out: Path, repairs: int, timeout: float,
              context: list[dict] | None = None) -> dict:
    """`context`: messages kept after the task in every request (harness.verify: last translation + its mismatches)."""
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "attempts", ignore_errors=True)     # same rule as Impl.lean and log.json: last run only
    initial = initial_messages(task)
    base = [*initial, *(context or [])]
    messages, rounds, ok = base, [], False
    for number in range(repairs + 1):
        row = {"round": number}
        attempt = out / "attempts" / str(number)
        attempt.mkdir(parents=True)
        (attempt / "messages.json").write_text(json.dumps(messages, indent=1, ensure_ascii=False), encoding="utf-8")
        started = time.monotonic()
        try:
            reply = ask(client, messages)
        except RuntimeError as error:               # includes EmptyContentError
            row.update(error=str(error)[:500], seconds=round(time.monotonic() - started))
            if isinstance(error, EmptyContentError):        # the model did answer: its tokens count
                row["meta"] = getattr(client, "last_meta", None)
            rounds.append(row)
            if number == repairs or not isinstance(error, EmptyContentError):
                break
            messages = [*base, {"role": "user", "content": f"{error}. Answer with the Lean body only, think less."}]
            continue
        row.update(seconds=round(time.monotonic() - started), meta=getattr(client, "last_meta", None))
        (attempt / "reply.txt").write_text(reply, encoding="utf-8")
        blocks = re.findall(r"```lean\n(.*?)```", reply, re.S)
        if blocks:
            for target in (out, attempt):
                (target / "Impl.lean").write_text(HEADER + blocks[-1] + FOOTER, encoding="utf-8")
            ok, checks, feedback = judge(out / "Impl.lean", blocks[-1], task, timeout)
            row.update(checks)
        else:
            feedback = "No ```lean block found. Return the body in one ```lean block."
            row["error"] = "no lean block"
        rounds.append(row)
        if ok:
            break
        messages = [*base, {"role": "assistant", "content": reply}, {"role": "user", "content": feedback}]
    # A call that got no answer (network, gateway) is not a bad translation; "meta" means that the model answered.
    failed_call = next((r["error"] for r in rounds if "error" in r and "meta" not in r), None)
    usage = [(r.get("meta") or {}).get("usage") or {} for r in rounds]
    result = {"endpoint": task["endpoint"], "declaration": task["expected_output"]["declarations"][0],
              "model": client.model, "temperature": getattr(client, "temperature", None),
              "max_tokens": getattr(client, "max_tokens", None),
              "reasoning_effort": getattr(client, "reasoning_effort", None),
              "prompt_sha256": messages_sha256(initial), "ok": ok, "rounds": len(rounds),
              "request_error": failed_call,
              "llm_seconds": sum(r.get("seconds", 0) for r in rounds),
              "prompt_tokens": sum(u.get("prompt_tokens", 0) for u in usage),
              "completion_tokens": sum(u.get("completion_tokens", 0) for u in usage)}
    (out / "log.json").write_text(json.dumps({**result, "attempts": rounds}, indent=1, ensure_ascii=False),
                                  encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("harness/config.qwen.yaml"))
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--repairs", type=int, default=4, help="max repair rounds after the first answer")
    parser.add_argument("--timeout", type=float, default=300, help="seconds for one lake check")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_translate")
    args = parser.parse_args()
    settings = load_settings(args.config)
    client = make_client(settings)
    tasks = load_tasks()
    wanted = args.only.split(",") if args.only else list(tasks)
    unknown = [e for e in wanted if e not in tasks]
    if unknown:
        raise SystemExit(f"unknown endpoint(s): {unknown}; available: {sorted(tasks)}")
    args.out.mkdir(parents=True, exist_ok=True)
    meta = prompt_meta(tasks, wanted)
    manifest = {
        "protocol": meta["protocol"],
        "method": "Direct Generation" if args.repairs == 0 else "Compiler Feedback",
        "repairs": args.repairs,
        "max_rounds_per_endpoint": args.repairs + 1,
        "model": client.model,
        "temperature": client.temperature,
        "max_tokens": client.max_tokens,
        "reasoning_effort": getattr(client, "reasoning_effort", None),
        "config": args.config.as_posix(),
        "endpoints": wanted,
        "prompt_source": meta["prompt_source"],
        "system_sha256": meta["system_sha256"],
        "prompt_sha256": meta["prompt_sha256"],
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                             encoding="utf-8")
    for endpoint in wanted:
        print(f"=== {endpoint}", flush=True)
        result = translate(client, tasks[endpoint], args.out / endpoint, args.repairs, args.timeout)
        with (args.out / "summary.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**result, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
        print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
