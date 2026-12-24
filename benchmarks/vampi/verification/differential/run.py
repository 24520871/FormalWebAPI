"""Differential test: the same request on the real VAmPI app and on each translated Impl.lean.

Inputs come from JSONL files in the shared format (inputs.py): by default the frozen set (inputs/frozen,
hash-checked against its MANIFEST.json). Each case's endpoint, Python view and Lean entry point come from
routes.py (manifest.json + T1 tasks), never from a table here. A case passes when HTTP status, Content-Type, body and the database afterwards are
equal in both variants (a 500 is the framework's response, so only its status is compared). Variants change only what cannot affect the real app for that request (parity of the clock;
whether a commit would succeed, for requests that write nothing), so a translation depending on them fails.
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from collections import Counter
from pathlib import Path

import inputs
import lean_side
from oracle import App, decode_issued_token, observe
from routes import endpoints, resolve

ROOT = Path(__file__).resolve().parents[4]


def parsed(text: str):
    try:
        return ["json", json.loads(text)]
    except ValueError:
        return ["text", text]


def normalise_reference(case: dict, reference: dict) -> dict:
    status = reference["status"]
    out = {"status": status}
    if status != 500:
        out["content_type"] = reference["content_type"]
    if status != 500 and reference["text"]:
        text = reference["text"]
        out["body"] = parsed(decode_issued_token(text) if case["function"] == "login_user" else text)
    return {"response": out, "state": reference["state"]}


def normalise_candidate(output: dict) -> dict:
    response = output["response"]
    if "external" in response:
        out = {"status": "external", "body": ["text", response["external"]]}
    else:
        out = {"status": response["status"]}
        if response["status"] != 500:
            out["content_type"] = response["content_type"]
            if "json" in response:
                out["body"] = ["json", response["json"]]
            elif "raw" in response:
                out["body"] = parsed(response["raw"])
    return {"response": out, "state": output["state"]}


def canonical(item) -> str:
    return json.dumps(item, sort_keys=True, ensure_ascii=False)


def by_id(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda row: row.get("id", 0))


def difference(expected: dict, actual: dict) -> dict:
    out = {}
    if canonical(expected["response"]) != canonical(actual["response"]):
        out["response"] = {"python": expected["response"], "lean": actual["response"]}
    for table in expected["state"]:
        python, lean = by_id(expected["state"][table]), by_id(actual["state"].get(table, []))
        if canonical(python) != canonical(lean):
            out[table] = {"python": python, "lean": lean}
    return out


def pattern(diff) -> str:
    """Short label used to group failures: `python status -> lean status (+ tables that differ)`."""
    if isinstance(diff, str):
        return diff
    response = diff.get("response")
    if not response:
        label = "same response"
    elif response["python"]["status"] != response["lean"]["status"]:
        label = f"{response['python']['status']} -> {response['lean']['status']}"
    else:
        label = "same status, other " + " and ".join(
            name for key, name in (("content_type", "Content-Type"), ("body", "body"))
            if canonical(response["python"].get(key)) != canonical(response["lean"].get(key)))
    tables = [t for t in diff if t != "response"]
    return label + (f", {'/'.join(tables)} differ" if tables else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, action="append",
                        help="JSONL input file; repeatable (default: every *.jsonl in inputs/frozen)")
    parser.add_argument("--impl-dir", type=Path, default=ROOT / "results/raw_outputs/vampi_translate",
                        help="directory holding <endpoint>/Impl.lean")
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_diff/report.json")
    args = parser.parse_args()

    files = args.inputs or sorted(inputs.FROZEN.glob("*.jsonl"))
    if not files:
        raise SystemExit(f"no frozen inputs in {inputs.FROZEN}; pass --inputs (e.g. inputs/dev/*.jsonl)")
    hashes = {str(f): inputs.check_frozen(f) for f in files}
    cases = []
    for case in inputs.load(files):
        route = resolve(case)                       # raises on an unknown route or mismatched params
        cases.append({**case, "endpoint": route["endpoint"], "function": route["function"]})
    app = App()
    wanted = args.only.split(",") if args.only else [e for e in endpoints() if any(c["endpoint"] == e for c in cases)]
    report, clean = {"inputs": {f: (h or "not frozen") for f, h in hashes.items()}}, True
    for name, digest in report["inputs"].items():
        print(f"input {name}: {'sha256 ' + digest if digest != 'not frozen' else 'NOT FROZEN (dev use only)'}")
    with tempfile.TemporaryDirectory(prefix="vampi-diff-lean-") as workdir:
        for endpoint in wanted:
            entry = report[endpoint] = {"passed": 0, "failed": [], "not_reached": 0}
            implementation = args.impl_dir / endpoint / "Impl.lean"
            evaluations, expected, names = [], [], []
            for case in (c for c in cases if c["endpoint"] == endpoint):
                now = int(time.time())
                case = {**case, "authorization": inputs.header(case, now)}
                route = endpoints()[endpoint]
                reference = app.request(case, route)
                if not reference["reached"]:
                    entry["not_reached"] += 1
                    continue
                facts = observe(app, case, route)
                even = now // 2 * 2
                unchanged = canonical(reference["state"]) == canonical(app_state(app, case["fixture"]))
                second = ("odd clock, commit fails", even + 1, False) if unchanged and reference["status"] != 500 \
                    else ("odd clock", even + 1, True)
                for variant, clock, commit in (("even clock", even, True), second):
                    evaluations.append((case, facts, clock, commit))
                    expected.append(normalise_reference(case, reference))
                    names.append((case["name"], variant))
            if not implementation.is_file() or not evaluations:
                entry["error"] = "no Impl.lean" if evaluations else "no case reached the handler"
                clean = False
            else:
                outputs, messages = lean_side.run(implementation.resolve(), endpoints()[endpoint], evaluations, Path(workdir),
                                                  timeout=3600)
                failed: dict[str, dict] = {}
                for index, (name, variant) in enumerate(names):
                    if index not in outputs:
                        diff = "no output from Lean"
                    elif not (diff := difference(expected[index], normalise_candidate(outputs[index]))):
                        continue
                    failed.setdefault(name, {"variants": [], "pattern": pattern(diff), "difference": diff})
                    failed[name]["variants"].append(variant)
                entry["passed"] = len({name for name, _ in names}) - len(failed)
                entry["failed"] = [{"case": name, **info} for name, info in failed.items()]
                if len(outputs) < len(evaluations):
                    entry["lean_messages"] = messages[:4000]
                clean = clean and not failed
            total = entry["passed"] + len(entry["failed"])
            status = "PASS" if total and not entry["failed"] and "error" not in entry else "FAIL"
            print(f"{status}  {endpoint:22} {entry['passed']}/{total} cases, {entry['not_reached']} stopped by connexion",
                  flush=True)
            for label, count in Counter(f["pattern"] for f in entry["failed"]).most_common():
                example = next(f["case"] for f in entry["failed"] if f["pattern"] == label)
                print(f"        {count:4} x {label}   e.g. {example}", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"report: {args.out}")
    return 0 if clean else 1


def app_state(app: App, fixture: dict) -> dict:
    """The fixture as `App.dump` would return it (all tables, ordered by id, booleans as bool)."""
    app.load(fixture)
    return app.dump()


if __name__ == "__main__":
    raise SystemExit(main())
