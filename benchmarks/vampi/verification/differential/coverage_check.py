"""How well an input file exercises the real VAmPI app. Runs only the Python side (no Lean, no translation).

Per endpoint: inputs, how many reached the view function (the rest were answered by connexion), and line /
branch coverage of the view plus the app functions it calls (scope.py), counting only that endpoint's own
requests. The `else` side of `if vuln` is left out: the app runs with vulnerable=1, so it cannot run.
Any other line or branch listed as never taken needs more inputs, or an entry in excused.json: `unreachable`
(checked against the source and by probing the real app) or `outside_format` (the app can get there, the input
format cannot express it). Excused places are reported apart, never counted as taken; an `unreachable` place that
does run is reported as an error of that list.
The JSON report also counts the inputs per outcome: each `return` of the view that ran, and HTTP 500.

    python coverage_check.py inputs/frozen/fuzz.jsonl [more.jsonl ...] [--json report.json]
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import coverage

import inputs
import scope
from routes import MANIFEST, endpoints, resolve


EXCUSED = json.loads((Path(__file__).parent / "excused.json").read_text(encoding="utf-8"))


def excuse(endpoint: str, result: dict) -> tuple[dict[str, str], list[str]]:
    """Move the excused places out of the missing ones: ({place: reason}, `unreachable` places that did run)."""
    unreachable = EXCUSED["unreachable"].get(endpoint, {})
    reasons = {**unreachable, **EXCUSED["outside_format"].get(endpoint, {})}
    missing = result["missing_lines"] + result["missing_branches"]
    for kind in ("missing_lines", "missing_branches"):
        result[kind] = [place for place in result[kind] if place not in reasons]
    return {p: reasons[p] for p in missing if p in reasons}, [p for p in unreachable if p not in missing]


def measure(functions: list[scope.Function], files: dict[str, dict]) -> dict:
    """Taken / never taken lines and branches of `functions`. `files`: coverage's data per app file."""
    out = {"lines": 0, "missing_lines": [], "branches": 0, "missing_branches": []}
    for function in functions:
        data, body, dead = files.get(function.file), scope.body_lines(function), scope.dead_lines(function)
        if data is None:
            raise SystemExit(f"coverage has no data for {function.file}")
        missing = [line for line in data["missing_lines"] if line in body]
        taken = [b for b in data["executed_branches"] if b[0] in body and b[1] not in dead]
        not_taken = [b for b in data["missing_branches"] if b[0] in body and b[1] not in dead]
        out["lines"] += sum(line in body for line in data["executed_lines"])
        out["branches"] += len(taken)
        out["missing_lines"] += [f"{function.name}:{line}" for line in missing]
        out["missing_branches"] += [f"{function.name}:{a}->{'exit' if b < 0 else b}" for a, b in not_taken]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--json", type=Path, help="also write the full result here")
    args = parser.parse_args()

    cases = [(case, resolve(case)) for case in inputs.load(args.files)]
    tracer = coverage.Coverage(branch=True, data_file=None, include=[str(Path(tempfile.gettempdir()) / "vampi-diff-*" / "*")])
    tracer.start()
    from oracle import App
    app = App()
    reached: dict[str, list[int]] = {e: [0, 0] for e in endpoints(with_lean=False)}
    outcomes: dict[str, Counter] = defaultdict(Counter)
    for case, route in cases:
        case = {**case, "authorization": inputs.header(case, int(time.time()))}
        tracer.switch_context(route["endpoint"])
        result = app.request(case, route)
        reached[route["endpoint"]][0] += 1
        reached[route["endpoint"]][1] += result["reached"]
        if result["reached"]:
            outcomes[route["endpoint"]]["HTTP 500" if result["status"] == 500 else f"return line {result['line']}"] += 1
    tracer.stop()

    manifest = {e["endpoint"]: e for e in json.loads(MANIFEST.read_text(encoding="utf-8"))["endpoints"]}
    out, incomplete = {}, 0
    print(f"{'endpoint':22} {'inputs':>6} {'reached':>7} {'lines':>9} {'branches':>9}  never taken")
    with tempfile.TemporaryDirectory() as tmp:
        for endpoint, (total, hit) in reached.items():
            if not total:
                print(f"{endpoint:22} {total:6} {hit:7}  no inputs")
                out[endpoint], incomplete = {"inputs": 0, "reached": 0}, incomplete + 1
                continue
            report = Path(tmp) / f"{endpoint}.json"
            tracer.json_report(outfile=str(report), contexts=[f"^{endpoint}$"])
            files = {Path(name).as_posix().split("/app/", 1)[1]: data for name, data
                     in json.loads(report.read_text(encoding="utf-8"))["files"].items() if "vampi-diff-" in name}
            entry = manifest[endpoint]
            functions = scope.scope(entry["source"].split("VAmPI/", 1)[1], entry["function"])
            result = measure(functions, files)
            totals = [result[kind] + len(result["missing_" + kind]) for kind in ("lines", "branches")]
            excused, wrong = excuse(endpoint, result)
            never = result["missing_lines"] + result["missing_branches"]
            incomplete += bool(never or wrong)
            lines = f"{result['lines']}/{totals[0]}"
            branches = f"{result['branches']}/{totals[1]}"
            print(f"{endpoint:22} {total:6} {hit:7} {lines:>9} {branches:>9}  "
                  + ("; ".join(filter(None, ["lines " * bool(result["missing_lines"]) + ", ".join(result["missing_lines"]),
                                             "branches " * bool(result["missing_branches"]) + ", ".join(result["missing_branches"])])) or "-")
                  + (f"  (excused: {', '.join(excused)})" if excused else "")
                  + (f"  ERROR in excused.json, these did run: {', '.join(wrong)}" if wrong else ""))
            out[endpoint] = {"inputs": total, "reached": hit, "outcomes": dict(outcomes[endpoint]), "functions": [f"{f.file}:{f.name}" for f in functions],
                             "lines_taken": result["lines"], "missing_lines": result["missing_lines"],
                             "branches_taken": result["branches"], "missing_branches": result["missing_branches"],
                             "excused": excused, "wrongly_excused": wrong}
    print(f"{len(reached) - incomplete}/{len(reached)} endpoints have every line and branch taken, except excused ones")
    if args.json:
        args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
