"""Held-out inputs of VAmPI: check and freeze them, then score translations on them and compute the generalization gap.
What the held-out set is, who may write it and how to read the numbers: docs/heldout.md.

  python -m harness.heldout check  [--drop]     # before freezing. --drop removes repeated and dev inputs from the files
  python -m harness.heldout freeze              # check, then write inputs/frozen/MANIFEST.json (sha256). Commit it
  python -m harness.heldout dev   [--only NAME,...]   # dev inputs only: needs no frozen set, prints the scores
  python -m harness.heldout score --out results/heldout_run_1 [--runs benchmarks/vampi/heldout_runs.json] [--only NAME,...]

`score` refuses to start unless inputs/frozen and its manifest are committed and unchanged. It never calls a model and
never sends anything to one. For each run in the --runs file and each of the 14 endpoints:
  1. the translation is checked again as in harness.translate (compiles, exact signature, no forbidden keyword);
  2. an accepted one is tested on the run's dev inputs and on the held-out inputs, by the same differential verifier.
A missing or rejected translation scores 0 on both sets: it stays in the denominator.
Output in --out: results.json (no request, fixture or response value) and report.md. Full verifier reports, which do hold
such values, stay in results/raw_outputs/heldout/ (Git ignored); a second call reuses them, so an interrupted run resumes.
`dev` does the same without the held-out inputs and fills the same cache: `score` does not repeat that part.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from .fuzzgen import load_routes
from .tasks import ROOT
from .translate import judge, load_tasks, read
from .verify import BASE, DIFFERENTIAL, PYTHON, body_of, differential

FROZEN = DIFFERENTIAL / "inputs/frozen"
RUNS = BASE / "heldout_runs.json"
WORK = ROOT / "results/raw_outputs/heldout"
# Every input set used so far for feedback or selection. Add a new one here before freezing another held-out set.
DEV = [DIFFERENTIAL / "inputs/dev/fuzz.jsonl", ROOT / "results/compiler_fuzz_run_1/inputs"]
FIELDS = ("fixture", "params", "auth", "body", "choices")


def tool(name: str):
    """A module of verification/differential, whose files import each other by bare name."""
    if str(DIFFERENTIAL) not in sys.path:
        sys.path.insert(0, str(DIFFERENTIAL))
    return importlib.import_module(name)


def jsonl(paths: list[Path]) -> list[Path]:
    files = [f for p in paths for f in (sorted(p.glob("*.jsonl")) if p.is_dir() else [p])]
    if missing := [str(f) for f in files if not f.is_file()]:
        raise SystemExit(f"no such input file: {missing}")
    return files


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in read(path).split("\n") if line.strip()]


def key(case: dict) -> str:
    """What a case tests, without its name: two cases with the same key are the same test."""
    fields = {f: case[f] for f in FIELDS if case.get(f) is not None or (f == "body" and f in case)}
    return json.dumps([case["method"], case["path"], {**fields, "params": case.get("params") or {}}], sort_keys=True)


def check(frozen: Path = FROZEN, dev: list[Path] | None = None, drop: bool = False) -> list[str]:
    """Problems of the held-out files; [] when they can be frozen."""
    files, problems = sorted(frozen.glob("*.jsonl")), []
    if not files:
        return [f"no *.jsonl in {frozen}"]
    if drop and (frozen / "MANIFEST.json").exists():
        return ["already frozen: the files must not change any more"]
    routes = {(r["method"], r["path"]): r for r in load_routes().values()}
    known = {key(case) for path in jsonl(DEV if dev is None else dev) for case in rows(path)}
    seen, names, kept_per, repeated, in_dev = set(), set(), Counter(), Counter(), Counter()
    for path in files:
        kept = []
        for case in rows(path):
            label = f"{path.name}:{case.get('name')}"
            route = routes.get((case.get("method"), case.get("path")))
            if route is None:
                problems.append(f"{label}: no such route")
                continue
            try:
                tool("generate").check_case({f: case[f] for f in FIELDS if f in case}, route)
            except ValueError as error:
                problems.append(f"{label}: {error}")
            if (path.name, case.get("name")) in names:
                problems.append(f"{label}: name used twice")
            names.add((path.name, case.get("name")))
            identity = key(case)
            if identity in seen:
                repeated[route["endpoint"]] += 1
            elif identity in known:
                in_dev[route["endpoint"]] += 1
            else:
                kept.append(case)
                kept_per[route["endpoint"]] += 1
            seen.add(identity)
        if drop:
            tool("inputs").write(path, kept)
    for route in routes.values():
        endpoint = route["endpoint"]
        print(f"{endpoint:22} {kept_per[endpoint]:5} inputs, {repeated[endpoint]} repeated, {in_dev[endpoint]} also in a dev set")
        if not kept_per[endpoint]:
            problems.append(f"{endpoint}: no held-out input")
    if not drop and (repeated or in_dev):
        problems.append(f"{sum(repeated.values())} repeated input(s) and {sum(in_dev.values())} also in a dev set: use --drop")
    return problems


def freeze(frozen: Path = FROZEN) -> Path:
    if (frozen / "MANIFEST.json").exists():
        raise SystemExit("already frozen; a new set needs a new directory or a commit that removes the old one, with the reason")
    if problems := check(frozen):
        raise SystemExit("not frozen:\n" + "\n".join(problems[:30]))
    return tool("inputs").freeze(frozen)


def require_committed(frozen: Path = FROZEN) -> str:
    """The commit that holds the frozen set, after checking that nothing in it differs from that commit."""
    if not (frozen / "MANIFEST.json").is_file():
        raise SystemExit(f"{frozen} is not frozen: run `python -m harness.heldout freeze` and commit it first")
    for path in sorted(frozen.glob("*.jsonl")):
        tool("inputs").check_frozen(path)       # exits when the sha256 is not the manifest's

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    if git("status", "--porcelain", "--", str(frozen)):
        raise SystemExit(f"commit {frozen} before scoring: the commit is the proof that it was fixed first")
    return git("log", "-1", "--format=%H", "--", str(frozen))


def digest(paths: list[Path]) -> str:
    return hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()


def test(impl: Path, endpoint: str, inputs: list[Path], work: Path, verifier=differential) -> dict:
    """Score of one accepted translation on one input set. The report is reused: same translation, same inputs."""
    here = work / digest(inputs)[:16]
    report = here / endpoint / "report.json"
    if report.is_file():
        entry = json.loads(read(report))[endpoint]
    else:
        report.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(impl, report.with_name("Impl.lean"))
        entry = verifier(endpoint, here, inputs)
    kinds = Counter(f["pattern"] for f in entry["failed"])      # statuses and table names only
    return {"passed": entry["passed"], "total": entry["passed"] + len(entry["failed"]), "mismatches": dict(kinds.most_common())}


def score_run(run: dict, tasks: dict, heldout: list[Path], timeout: float, work: Path = WORK,
              verifier=differential, judge=judge) -> list[dict]:
    """One row per endpoint. With no held-out file, only the dev inputs are tested."""
    dev, out = jsonl([ROOT / p for p in run["dev"]]), []
    for endpoint, task in tasks.items():
        source = ROOT / run["translations"] / endpoint / "Impl.lean"
        row = {"endpoint": endpoint, "accepted": False, "dev": None, "heldout": None}
        out.append(row)
        if source.is_file():
            row["sha256"] = digest([source])
            here = work / row["sha256"][:16]
            impl, verdict = here / "Impl.lean", here / "accepted.json"
            if not verdict.is_file():
                here.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, impl)
                verdict.write_text(json.dumps(judge(impl, body_of(impl), task, timeout)[0]), encoding="utf-8")
            row["accepted"] = json.loads(read(verdict))
            if row["accepted"]:
                row["dev"] = test(impl, endpoint, dev, here, verifier)
                row["heldout"] = test(impl, endpoint, heldout, here, verifier) if heldout else None
        shown = [f"{r['passed']}/{r['total']}" if (r := row[s]) else "-" for s in ("dev", "heldout")]
        print(f"  {endpoint:22} {'accepted' if row['accepted'] else 'REJECTED':8}  dev {shown[0]:>9}"
              + (f"  held-out {shown[1]:>9}" if heldout else ""), flush=True)
    return out


def rate(result: dict | None) -> float:
    return result["passed"] / result["total"] if result and result["total"] else 0.0


def perfect(result: dict | None) -> bool:
    return bool(result) and result["total"] > 0 and result["passed"] == result["total"]


def summarise(endpoints: list[dict]) -> dict:
    """Every endpoint weighs the same, whatever its number of inputs; a rejected translation counts as 0 on both sets."""
    n = len(endpoints)
    dev, held = (100 * sum(rate(e[s]) for e in endpoints) / n for s in ("dev", "heldout"))
    lost = [e["endpoint"] for e in endpoints if perfect(e["dev"]) and not perfect(e["heldout"])]
    return {"endpoints": n, "accepted": sum(e["accepted"] for e in endpoints),
            "perfect_dev": sum(perfect(e["dev"]) for e in endpoints),
            "perfect_heldout": sum(perfect(e["heldout"]) for e in endpoints),
            "perfect_dev_only": lost,
            "pass_rate_dev": round(dev, 2), "pass_rate_heldout": round(held, 2), "gap": round(dev - held, 2)}


def report(results: dict) -> str:
    head = ("| Run | Phương pháp | Compile + chữ ký | Đúng hết dev | Đúng hết held-out | Pass rate dev | Pass rate held-out | Gap (điểm %) |\n"
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |\n")
    lines = ["# Điểm held-out và generalization gap (VAmPI)\n",
             f"Chấm lúc {results['scored_at']}, bộ held-out ở commit `{results['heldout']['commit'][:12]}`. "
             "Cách đọc số liệu: `docs/heldout.md`. PASS không phải chứng minh hình thức.\n", "## Từng run\n", head.rstrip()]
    for run in results["runs"]:
        s, n = run["summary"], run["summary"]["endpoints"]
        lines.append(f"| {run['name']} | {run['method']} | {s['accepted']}/{n} | {s['perfect_dev']}/{n} | {s['perfect_heldout']}/{n} | "
                     f"{s['pass_rate_dev']:.1f}% | {s['pass_rate_heldout']:.1f}% | {s['gap']:+.1f} |")
    lines += ["\n## Trung bình theo phương pháp\n", "| Phương pháp | Số run | Đúng hết held-out (từng run) | Pass rate held-out | Gap (điểm %) |",
              "| --- | ---: | --- | ---: | ---: |"]
    methods = defaultdict(list)
    for run in results["runs"]:
        methods[run["method"]].append(run["summary"])
    for method, group in methods.items():
        mean = {k: sum(s[k] for s in group) / len(group) for k in ("pass_rate_heldout", "gap")}
        lines.append(f"| {method} | {len(group)} | {', '.join(str(s['perfect_heldout']) for s in group)} | "
                     f"{mean['pass_rate_heldout']:.1f}% | {mean['gap']:+.1f} |")
    lines.append("\n## Endpoint đúng hết dev nhưng sai trên held-out\n")
    for run in results["runs"]:
        for e in run["endpoints"]:
            if e["endpoint"] in run["summary"]["perfect_dev_only"]:
                h = e["heldout"]
                kinds = "; ".join(f"{count} × `{kind}`" for kind, count in h["mismatches"].items())
                lines.append(f"- {run['name']}, `{e['endpoint']}`: held-out {h['passed']}/{h['total']} ({kinds})")
    if lines[-1].startswith("\n##"):
        lines.append("Không có.")
    return "\n".join(lines) + "\n"


def dev_table(scored: list[tuple[str, dict]]) -> str:
    """Scores on the dev inputs only; no held-out column and no gap, which were not measured."""
    lines = [f"{'run':12} {'accepted':>8} {'all dev correct':>15} {'dev pass rate':>13}"]
    for name, s in scored:
        n = s["endpoints"]
        lines.append(f"{name:12} {s['accepted']:>5}/{n} {s['perfect_dev']:>12}/{n} {s['pass_rate_dev']:>12.1f}%")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("--drop", action="store_true")
    commands.add_parser("freeze")
    scoring = commands.add_parser("score")
    scoring.add_argument("--out", type=Path, required=True, help="new directory for results.json and report.md")
    for command in (commands.add_parser("dev"), scoring):
        command.add_argument("--runs", type=Path, default=RUNS)
        command.add_argument("--only", help="comma-separated run names")
        command.add_argument("--timeout", type=float, default=300, help="seconds for one lake check")
    args = parser.parse_args()
    if args.command == "check":
        problems = check(drop=args.drop)
        print("\n".join(problems[:30]) or "ok")
        return bool(problems)
    if args.command == "freeze":
        print(f"{freeze()}: commit it before scoring anything")
        return 0
    if not PYTHON.is_file():
        raise SystemExit(f"verifier environment not found ({PYTHON}); see {DIFFERENTIAL / 'README.md'}")
    if args.command == "score" and (args.out / "results.json").exists():
        raise SystemExit(f"{args.out} already holds a score")
    runs = json.loads(read(args.runs))["runs"]
    if args.only:
        wanted = args.only.split(",")
        if unknown := set(wanted) - {r["name"] for r in runs}:
            raise SystemExit(f"unknown run(s): {sorted(unknown)}")
        runs = [r for r in runs if r["name"] in wanted]
    if missing := [r["name"] for r in runs if not (ROOT / r["translations"]).is_dir()]:
        raise SystemExit(f"translations not found for: {missing}")
    if args.command == "dev":
        tasks, scored = load_tasks(), []
        for number, run in enumerate(runs, 1):
            print(f"=== {run['name']} ({number}/{len(runs)})", flush=True)
            scored.append((run["name"], summarise(score_run(run, tasks, [], args.timeout))))
        print("\n" + dev_table(scored))
        return 0
    commit, heldout, tasks = require_committed(), jsonl([FROZEN]), load_tasks()
    results = {"scored_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "heldout": {"commit": commit, "files": json.loads(read(FROZEN / "MANIFEST.json"))}, "runs": []}
    for run in runs:
        print(f"=== {run['name']}", flush=True)
        endpoints = score_run(run, tasks, heldout, args.timeout)
        results["runs"].append({**run, "summary": summarise(endpoints), "endpoints": endpoints})
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out / "report.md").write_text(report(results), encoding="utf-8")
    print(report(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
