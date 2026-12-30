"""Verify loop for VAmPI: translate -> compile -> differential test -> tell the model what KIND of mismatch
remains -> translate again, until every dev case passes or --rounds is used up.

Separate from the compile-repair loop inside harness.translate, which still runs within each verify round.

What the model sees after a failed round: its own last translation, and per kind of mismatch the number of
cases, the status codes, whether Content-Type differs, which response fields differ and which tables differ. It never sees a case name, a
request, a fixture, or any value from a response or the database: `describe` builds the message only from
statuses, counts and names that occur in the app's source. The full reports stay on disk.

Only dev inputs are allowed here. Inputs used for feedback can no longer measure the translation, so the
final score must come from inputs/frozen, which this script refuses.

Usage (repo root; Windows: set PYTHONUTF8=1):
  python -m harness.verify --config harness/config.qwen.yaml [--only home,user_me] [--rounds 5] [--repairs 2]
Budget: --rounds fuzz rounds per endpoint, each with 1 + --repairs model calls at most (default 5 x 3 = 15).
--start-from <dir>: do not translate again. Round 0 is <dir>/<endpoint>/Impl.lean as it is, compiled and tested without
a model call; the --rounds rounds after it correct it. What that translation cost (its log.json) is counted in.
Output: results/raw_outputs/vampi_verify/<time>/
  round_<n>/<endpoint>/{Impl.lean,log.json,report.json}, final/<endpoint>/Impl.lean (best round), summary.jsonl,
  results.json (configuration, sha256 of the inputs, cost per endpoint and in total)
Cost is counted as in results/direct_generation_run_1: `ok` = compiles with the task's signature, `model_calls` = every
answer asked for, empty and rejected ones included, `llm_seconds` = time spent waiting for them. `verified` = also
passes every dev case.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path

from .config import load_settings
from .tasks import ROOT
from .translate import BASE, FOOTER, HEADER, judge, load_tasks, make_client, prompt_meta, read, translate

DIFFERENTIAL = BASE / "verification/differential"
PYTHON = BASE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
COST = ("prompt_tokens", "completion_tokens", "model_calls", "llm_seconds")
DEV_INPUTS = [DIFFERENTIAL / "inputs/dev/fuzz.jsonl"]


def source_words() -> str:
    """App source: a response field name is shown to the model only if it is a literal in here."""
    return "\n".join(read(p) for p in sorted((BASE / "data/raw/vampi/VAmPI").rglob("*.py")))


def differing_fields(python, lean, source: str, path: str = "") -> set[str]:
    """Paths of the JSON fields that differ, without their values."""
    if type(python) is not type(lean):
        return {f"{path or 'body'} (different JSON type)"}
    if isinstance(python, dict):
        out = set()
        for key in python.keys() | lean.keys():
            known = f"'{key}'" in source or f'"{key}"' in source
            name = f"{path}.{key}".lstrip(".") if known else f"{path}.<field>".lstrip(".")
            if key not in lean:
                out.add(f"{name} (missing in Lean)")
            elif key not in python:
                out.add(f"{name} (only in Lean)")
            else:
                out |= differing_fields(python[key], lean[key], source, name)
        return out
    if isinstance(python, list):
        if len(python) != len(lean):
            return {f"{path or 'body'} (different length)"}
        return set().union(*(differing_fields(p, q, source, f"{path}[]") for p, q in zip(python, lean)))
    return set() if python == lean else {path or "body"}


def describe(difference, source: str) -> str:
    """One mismatch as a label that holds no input, fixture or output value."""
    if not isinstance(difference, dict):
        return "the Lean function produced no result"
    parts = []
    if response := difference.get("response"):
        python, lean = response["python"], response["lean"]
        if lean["status"] == "external":
            parts.append(f"Python returns status {python['status']}, Lean returns `.external` "
                         "(an Environment function had no observation for the argument it was given)")
        elif python["status"] != lean["status"]:
            parts.append(f"Python returns status {python['status']}, Lean returns {lean['status']}")
        else:
            if python.get("content_type") != lean.get("content_type"):
                parts.append(f"both return status {python['status']} but the Content-Type headers differ")
            a, b = python.get("body"), lean.get("body")
            if a != b or parts == []:       # `==` on bodies equates 1, 1.0 and true; the verifier does not
                if a is None or b is None:
                    what = "one side has no body"
                elif a[0] != b[0]:
                    what = f"Python's body is {a[0]}, Lean's is {b[0]}"
                else:
                    what = "differing fields: " + ", ".join(sorted(differing_fields(a[1], b[1], source)))
                parts.append(f"both return status {python['status']} but the bodies differ ({what})")
    tables = sorted(t for t in difference if t != "response")
    if tables:
        parts.append(f"the database afterwards differs in: {', '.join(tables)}")
    return "; ".join(parts)


def feedback(entry: dict, source: str, unchanged: bool) -> str:
    kinds = Counter(describe(f["difference"], source) for f in entry["failed"])
    total = entry["passed"] + len(entry["failed"])
    return (f"Your translation compiles, but it does not behave like the Python app on {len(entry['failed'])} of "
            f"{total} hidden test cases. Kinds of mismatch:\n"
            + "".join(f"- {count} cases: {kind}\n" for kind, count in kinds.most_common())
            + ("This is the same code as in your previous attempt; it must change.\n" if unchanged else "")
            + "The test inputs are hidden. Re-read the Python handler and everything it calls, including uncaught "
              "exceptions, and the doc comments of the Lean library; find the cause and fix it in general, not for "
              "particular values. Return the full corrected body in one ```lean block, without the header.")


def differential(endpoint: str, round_dir: Path, inputs: list[Path]) -> dict:
    """Run the differential verifier on one translation; returns its report entry."""
    report = round_dir / endpoint / "report.json"
    command = [str(PYTHON), str(DIFFERENTIAL / "run.py"), "--only", endpoint, "--impl-dir", str(round_dir),
               "--out", str(report)]
    for path in inputs:
        command += ["--inputs", str(path)]
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET"))}
    done = subprocess.run(command, cwd=ROOT, env={**env, "PYTHONUTF8": "1"}, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if not report.is_file():
        raise RuntimeError(f"verifier failed on {endpoint}: {done.stderr[-2000:]}")
    entry = json.loads(read(report))[endpoint]
    if "error" in entry:
        raise RuntimeError(f"verifier failed on {endpoint}: {entry['error']}")
    return entry


def body_of(implementation: Path) -> str:
    return read(implementation).removeprefix(HEADER).removesuffix(FOOTER)


def correction(body: str, message: str) -> list[dict]:
    return [{"role": "assistant", "content": f"```lean\n{body}```"}, {"role": "user", "content": message}]


def reuse(task: dict, start: Path, out: Path, timeout: float) -> dict:
    """Stands in for `translate` in round 0: an existing translation, checked again, with the cost in its log."""
    out.mkdir(parents=True)
    source = start / task["endpoint"]
    shutil.copyfile(source / "Impl.lean", out / "Impl.lean")
    log = json.loads(read(source / "log.json"))
    ok, checks, _ = judge(out / "Impl.lean", body_of(out / "Impl.lean"), task, timeout)
    result = {"endpoint": task["endpoint"], "model": log["model"], "ok": ok,
              **{key: log[key] for key in ("rounds", "llm_seconds", "prompt_tokens", "completion_tokens")}}
    (out / "log.json").write_text(json.dumps({**result, "reused_from": source.as_posix(), **checks}, indent=1,
                                             ensure_ascii=False), encoding="utf-8")
    return result


def verify_endpoint(client, task: dict, out: Path, rounds: int, repairs: int, timeout: float,
                    inputs: list[Path], source: str, check=differential, start: Path | None = None,
                    max_calls: int | None = None) -> dict:
    """`max_calls`: limit on model calls over all rounds, compile repairs and a reused translation included."""
    endpoint, context, previous, best, history = task["endpoint"], None, None, None, []
    left = float("inf") if max_calls is None else max_calls
    for number in range(rounds + (start is not None)):
        if left < 1:
            break
        round_dir = out / f"round_{number}"
        reused = start is not None and number == 0
        result = (reuse(task, start, round_dir / endpoint, timeout) if reused
                  else translate(client, task, round_dir / endpoint, min(repairs, left - 1), timeout, context))
        left -= result["rounds"]
        row = {"round": number, **({"reused": True} if reused else {}), "compiled": result["ok"],
               "prompt_tokens": result["prompt_tokens"],
               "completion_tokens": result["completion_tokens"], "model_calls": result["rounds"],
               "llm_seconds": result["llm_seconds"], "request_error": result.get("request_error")}
        history.append(row)
        implementation = round_dir / endpoint / "Impl.lean"
        if not result["ok"]:            # nothing to test; ask again from the last version that compiled
            print(f"  round {number}: does not compile after {result['rounds']} attempt(s)", flush=True)
            if best is None and implementation.is_file():       # none did yet: go on from this one and its errors
                body = body_of(implementation)
                context = correction(body, judge(implementation, body, task, timeout)[2])
            continue
        try:
            entry = check(endpoint, round_dir, inputs)
        except RuntimeError as error:       # the verifier broke, not the translation; what was spent still counts
            row["error"] = str(error)
            print(f"  round {number}: {error}", flush=True)
            break
        failed = len(entry["failed"])
        row.update(passed=entry["passed"], failed=failed)
        print(f"  round {number}: {entry['passed']}/{entry['passed'] + failed} cases", flush=True)
        if best is None or failed < best[1]:
            best = (number, failed)
            (out / "final" / endpoint).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(implementation, out / "final" / endpoint / "Impl.lean")
        if not failed:
            break
        body = body_of(implementation)
        context = correction(body, feedback(entry, source, unchanged=body == previous))
        previous = body
    return {"endpoint": endpoint, "model": client.model, "ok": any(row["compiled"] for row in history),
            "verified": best is not None and best[1] == 0,
            "best_round": best and best[0], "best_failed": best and best[1],
            **{key: sum(row[key] for row in history) for key in COST}, "rounds": history}


def collect(rows: list[dict]) -> dict:
    """Totals and one cost line per endpoint, from the rows of a summary.jsonl (this script's or harness.translate's)."""
    endpoints = []
    for row in rows:
        rounds = row["rounds"] if isinstance(row["rounds"], int) else len(row["rounds"])
        endpoints.append({"endpoint": row["endpoint"], "ok": bool(row.get("ok")),
                          **({"verified": row["verified"]} if "verified" in row else {}), "rounds": rounds,
                          **{key: row.get(key, rounds if key == "model_calls" else 0) for key in COST}})
    total = {key: sum(e[key] for e in endpoints) for key in COST}
    ok = sum(e["ok"] for e in endpoints)
    return {"completed": len(endpoints), "ok": ok, "fail": len(endpoints) - ok,
            **({"verified": sum(e.get("verified", False) for e in endpoints)} if any("verified" in e for e in endpoints) else {}),
            "prompt_tokens": total["prompt_tokens"], "completion_tokens": total["completion_tokens"],
            "total_tokens": total["prompt_tokens"] + total["completion_tokens"],
            "model_calls": total["model_calls"], "llm_seconds": total["llm_seconds"], "endpoints": endpoints}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("harness/config.qwen.yaml"))
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--rounds", type=int, default=5, help="max fuzz rounds per endpoint")
    parser.add_argument("--repairs", type=int, default=2, help="max compile repairs inside one fuzz round")
    parser.add_argument("--max-calls", type=int, help="max model calls per endpoint over all rounds, compile repairs included")
    parser.add_argument("--start-from", type=Path, help="directory holding <endpoint>/{Impl.lean,log.json} to correct")
    parser.add_argument("--timeout", type=float, default=300, help="seconds for one lake check")
    parser.add_argument("--inputs", type=Path, action="append", help="dev JSONL; repeatable (default: inputs/dev/fuzz.jsonl)")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_verify" / time.strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    inputs = [p.resolve() for p in args.inputs or DEV_INPUTS]
    if any((DIFFERENTIAL / "inputs/frozen").resolve() in p.parents for p in inputs):
        raise SystemExit("inputs/frozen is for the final score only; use inputs/dev for feedback")
    tasks = load_tasks()
    wanted = args.only.split(",") if args.only else list(tasks)
    if unknown := [e for e in wanted if e not in tasks]:
        raise SystemExit(f"unknown endpoint(s): {unknown}; available: {sorted(tasks)}")
    start = args.start_from and args.start_from.resolve()
    if start and (missing := [e for e in wanted if not all((start / e / f).is_file() for f in ("Impl.lean", "log.json"))]):
        raise SystemExit(f"no Impl.lean or log.json in {start} for: {missing}")
    settings = load_settings(args.config)
    client = make_client(settings)
    out, source = args.out.resolve(), source_words()
    names = {(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in inputs}
    out.mkdir(parents=True)
    meta = prompt_meta(tasks, wanted)
    setup = {"protocol": meta["protocol"], "method": "Compiler + Semantic Feedback",
             "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
             "rounds": args.rounds, "repairs": args.repairs, "max_calls": args.max_calls,
             "start_from": start and (start.relative_to(ROOT) if start.is_relative_to(ROOT) else start).as_posix(),
             "model": client.model, "temperature": client.temperature,
             "max_tokens": client.max_tokens, "reasoning_effort": getattr(client, "reasoning_effort", None),
             "config": args.config.as_posix(), "inputs": names,
             "prompt_source": meta["prompt_source"], "system_sha256": meta["system_sha256"],
             "prompt_sha256": meta["prompt_sha256"],
             "scope": "compile + signature/keyword check, and the dev cases used as feedback; not a frozen score or a proof"}
    manifest = {**setup, "endpoints": wanted}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"model {client.model}, output {out}", flush=True)
    rows = []
    for endpoint in wanted:
        print(f"=== {endpoint}", flush=True)
        rows.append(verify_endpoint(client, tasks[endpoint], out, args.rounds, args.repairs, args.timeout, inputs, source,
                                    start=start, max_calls=args.max_calls))
        with (out / "summary.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")
        results = {**setup, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **collect(rows)}
        (out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{results['verified']}/{len(wanted)} endpoints pass every dev case, {results['ok']} compile; "
          f"{results['total_tokens']} tokens, {results['model_calls']} calls, {results['llm_seconds']} s; "
          f"best versions: {out / 'final'}")
    return 0 if results["verified"] == len(wanted) else 1


if __name__ == "__main__":
    raise SystemExit(main())
