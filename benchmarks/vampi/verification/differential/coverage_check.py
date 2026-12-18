"""How well an input file exercises the real VAmPI app. Runs only the Python side (no Lean, no translation).

Per endpoint: inputs, how many reached the view function (the rest were answered by connexion), and line /
branch coverage of that view function (lines from manifest.json `source_lines`), with the lines and
branches never taken. Also coverage of models/*.py, which the views call.
Branches under `if vuln: ... else:` are unreachable by design (the app runs with vulnerable=1).

    python coverage_check.py inputs/frozen/fuzz.jsonl [more.jsonl ...] [--json report.json]
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import coverage

import inputs
from routes import MANIFEST, endpoints, resolve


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
    for case, route in cases:
        case = {**case, "authorization": inputs.header(case, int(time.time()))}
        result = app.request(case, route)
        reached[route["endpoint"]][0] += 1
        reached[route["endpoint"]][1] += result["reached"]
    tracer.stop()
    with tempfile.TemporaryDirectory() as tmp:
        report_file = Path(tmp) / "coverage.json"
        tracer.json_report(outfile=str(report_file))
        files = json.loads(report_file.read_text(encoding="utf-8"))["files"]

    def data_for(relative: str) -> dict:
        key = next(k for k in files if "vampi-diff-" in k and Path(k).as_posix().endswith(relative))
        return files[key]

    manifest = {e["endpoint"]: e for e in json.loads(MANIFEST.read_text(encoding="utf-8"))["endpoints"]}
    out = {}
    print(f"{'endpoint':22} {'inputs':>6} {'reached':>7} {'lines':>9} {'branches':>9}  never taken")
    for endpoint, (total, hit) in reached.items():
        entry = manifest[endpoint]
        first, last = entry["source_lines"]
        data = data_for(entry["source"].split("VAmPI/", 1)[1])
        inside = lambda line: first <= line <= last
        executed = [l for l in data["executed_lines"] if inside(l)]
        missing = [l for l in data["missing_lines"] if inside(l)]
        taken = [b for b in data.get("executed_branches", []) if inside(b[0])]
        not_taken = [b for b in data.get("missing_branches", []) if inside(b[0])]
        lines = f"{len(executed)}/{len(executed) + len(missing)}"
        branches = f"{len(taken)}/{len(taken) + len(not_taken)}"
        print(f"{endpoint:22} {total:6} {hit:7} {lines:>9} {branches:>9}  "
              f"lines {missing or '-'}, branches {[f'{a}->{b}' for a, b in not_taken] or '-'}")
        out[endpoint] = {"inputs": total, "reached": hit, "source": entry["source"], "lines": [first, last],
                         "missing_lines": missing, "missing_branches": not_taken}
    for name in ("models/user_model.py", "models/books_model.py"):
        summary = data_for(name)["summary"]
        print(f"{name}: lines {summary['covered_lines']}/{summary['num_statements']}, "
              f"branches {summary.get('covered_branches', 0)}/{summary.get('num_branches', 0)}, "
              f"missing lines {data_for(name)['missing_lines']}")
        out[name] = {"summary": summary, "missing_lines": data_for(name)["missing_lines"]}
    if args.json:
        args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
