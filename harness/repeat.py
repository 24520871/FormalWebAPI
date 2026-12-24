"""Repeated Generation for VAmPI: k independent translations of each endpoint, then keep the best one.

Every translation is one model call with the same request (system + task). Nothing from another translation
(code, compiler errors, test results) is ever sent to the model, and there is no repair round.

The selected translation is, in this order:
  1. one that is accepted by harness.translate: it compiles, has the task's name and signature, and uses no
     forbidden keyword (sorry, admit, axiom, ...). If none is accepted, the endpoint fails and nothing is selected;
  2. the one that passes the most dev cases of the differential verifier;
  3. on a tie, the earliest.
All k translations are always generated, even after a perfect one, so every endpoint costs the same k calls.

The dev cases choose the translation, so they cannot measure it: the final score must come from inputs/frozen,
which this script refuses.

Usage (repo root; Windows: set PYTHONUTF8=1):
  python -m harness.repeat --config harness/config.yaml [--only home,user_me] [--k 5]
Output: results/raw_outputs/vampi_repeat/<time>/
  manifest.json, sample_<n>/<endpoint>/{Impl.lean,log.json,report.json,attempts/}, final/<endpoint>/Impl.lean
  (the selected translation), summary.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import time
from pathlib import Path

from .config import load_settings
from .tasks import ROOT
from .translate import load_tasks, make_client, read, translate
from .verify import DEV_INPUTS, DIFFERENTIAL, PYTHON, differential


def select(samples: list[dict]) -> dict | None:
    """Best accepted sample: most dev cases passed, then earliest. A sample the verifier could not score ranks last."""
    accepted = [s for s in samples if s["accepted"]]
    return min(accepted, key=lambda s: (-s.get("passed", -1), s["sample"]), default=None)


def request_error(log: Path) -> str | None:
    """The error of a call that got no answer from the model (network, gateway), which is not a bad translation."""
    call = json.loads(read(log))["attempts"][0]
    return call["error"] if "error" in call and "meta" not in call else None


def repeat_endpoint(client, task: dict, out: Path, k: int, timeout: float, inputs: list[Path],
                    check=differential) -> dict:
    endpoint, samples = task["endpoint"], []
    for number in range(k):
        sample_dir = out / f"sample_{number}"
        result = translate(client, task, sample_dir / endpoint, 0, timeout)
        implementation = sample_dir / endpoint / "Impl.lean"
        row = {"sample": number, "accepted": result["ok"], "prompt_tokens": result["prompt_tokens"],
               "completion_tokens": result["completion_tokens"], "llm_seconds": result["llm_seconds"]}
        samples.append(row)
        if implementation.is_file():
            row["sha256"] = hashlib.sha256(implementation.read_bytes()).hexdigest()
        if error := request_error(sample_dir / endpoint / "log.json"):
            row["error"] = f"model call failed: {error}"
        elif result["ok"]:
            try:
                entry = check(endpoint, sample_dir, inputs)
                row.update(passed=entry["passed"], failed=len(entry["failed"]))
            except RuntimeError as failure:
                row["error"] = str(failure)
        print(f"  sample {number}: " + (row.get("error") or (f"{row['passed']}/{row['passed'] + row['failed']} cases"
              if result["ok"] else "rejected (compilation, signature or forbidden keyword)"))
              + f" [{row['prompt_tokens']}+{row['completion_tokens']} tokens, {row['llm_seconds']} s]", flush=True)
    best = select(samples)
    if best:
        (out / "final" / endpoint).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out / f"sample_{best['sample']}" / endpoint / "Impl.lean", out / "final" / endpoint / "Impl.lean")
    return {"endpoint": endpoint, "model": client.model, "k": k, "selected": best and best["sample"],
            "passed": best and best.get("passed"), "failed": best and best.get("failed"),
            "accepted": sum(s["accepted"] for s in samples),
            "distinct": len({s["sha256"] for s in samples if "sha256" in s}),     # 1 means the k calls gave one answer
            "errors": sum("error" in s for s in samples),       # not 0: the selection did not see k scored samples
            **{key: sum(s[key] for s in samples) for key in ("prompt_tokens", "completion_tokens", "llm_seconds")},
            "samples": samples}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("harness/config.yaml"))
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--k", type=int, default=5,
                        help="independent translations per endpoint (default 5: the most calls harness.translate makes)")
    parser.add_argument("--timeout", type=float, default=300, help="seconds for one lake check")
    parser.add_argument("--inputs", type=Path, action="append", help="dev JSONL; repeatable (default: inputs/dev/fuzz.jsonl)")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_repeat" / time.strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    if args.k < 1:
        raise SystemExit("--k must be at least 1")
    inputs = [p.resolve() for p in args.inputs or DEV_INPUTS]
    if any((DIFFERENTIAL / "inputs/frozen").resolve() in p.parents for p in inputs):
        raise SystemExit("inputs/frozen is for the final score only; use inputs/dev to select")
    if not PYTHON.is_file():        # before any model call: without it no translation can be scored
        raise SystemExit(f"verifier environment not found ({PYTHON}); see {DIFFERENTIAL / 'README.md'}")
    tasks = load_tasks()
    wanted = args.only.split(",") if args.only else list(tasks)
    if unknown := [e for e in wanted if e not in tasks]:
        raise SystemExit(f"unknown endpoint(s): {unknown}; available: {sorted(tasks)}")
    settings = load_settings(args.config)
    client = make_client(settings)
    out = args.out.resolve()
    out.mkdir(parents=True)
    (out / "manifest.json").write_text(json.dumps({
        "method": "Repeated Generation", "k": args.k, "model": client.model, "temperature": client.temperature,
        "max_tokens": client.max_tokens, "reasoning_effort": client.reasoning_effort, "endpoints": wanted, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "inputs": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}}, indent=1), encoding="utf-8")
    print(f"model {client.model}, k={args.k}, output {out}", flush=True)
    selected = perfect = errors = 0
    for endpoint in wanted:
        print(f"=== {endpoint}", flush=True)
        result = repeat_endpoint(client, tasks[endpoint], out, args.k, args.timeout, inputs)
        selected += result["selected"] is not None
        perfect += result["failed"] == 0
        errors += result["errors"]
        with (out / "summary.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
        print(f"  selected: {result['selected']}, distinct answers: {result['distinct']}/{args.k}", flush=True)
    print(f"{selected}/{len(wanted)} endpoints have an accepted translation, {perfect} pass every dev case; "
          f"selected versions: {out / 'final'}")
    if errors:
        print(f"WARNING: {errors} sample(s) were not generated or not scored; see `error` in {out / 'summary.jsonl'}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
