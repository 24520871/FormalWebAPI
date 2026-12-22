#!/usr/bin/env python3
"""Generate a Java → Lean candidate in its own P5/P6 workspace. No model calls."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import gen_router
from transpiler import emit
from transpiler.lower import Lowerer, Unsupported


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def frontend(source, classpath=None):
    args = ["java", str(HERE.parent / "transpiler/Frontend.java"), str(source)]
    if classpath:
        args.append(classpath)
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if result.returncode:
        raise ValueError("javac frontend failed: " + result.stderr[-2000:])
    return json.loads(result.stdout)


def source_digest(root):
    digest = hashlib.sha256()
    for source in sorted(root.rglob("*.java")):
        digest.update(source.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(source.read_bytes()).digest())
    return digest.hexdigest()


def lake_env():
    env = os.environ.copy()
    elan = ROOT / ".tools/elan"
    if not shutil.which("lake") and (elan / "bin/lake").exists():
        env["ELAN_HOME"] = str(elan)
        env["PATH"] = str(elan / "bin") + os.pathsep + env["PATH"]
    return env


def prepare(workspace, raw, router, translated):
    """Share the contract and runtime, never copy LLM implementations or spec files."""
    api = router["lean_api_id"]
    for name in ("lean-toolchain", "lakefile.lean", "lake-manifest.json"):
        shutil.copyfile(ROOT / name, workspace / name)
    shutil.copytree(HERE.parent / "transpiler/third_party", workspace / "third_party")
    project = workspace / "WebApiBench"
    shutil.copytree(ROOT / "WebApiBench/Common", project / "Common")
    shutil.copyfile(ROOT / "WebApiBench/Common.lean", project / "Common.lean")
    impl = project / api / "Impl"
    impl.mkdir(parents=True)
    shutil.copyfile(ROOT / "WebApiBench" / api / "Types.lean", impl.parent / "Types.lean")
    handlers = [h for h, ops in translated]
    routes = gen_router.route_table(handlers)
    dest = workspace / "raw" / raw.name
    dest.mkdir(parents=True)
    shutil.copyfile(raw / "openapi.json", dest / "openapi.json")
    dump(dest / "router.json", dict(router, handlers=handlers, routes=routes))
    (impl / "Router.lean").write_text(gen_router.render_router(api, raw.name, routes), encoding="utf-8")
    (impl / "Handlers.lean").write_text(emit.render(api, translated), encoding="utf-8")


def run(sample, out, classpath=None, check=True, save_ast=False):
    if not re.fullmatch("[a-zA-Z0-9_-]+", sample):
        raise ValueError("invalid sample id")
    raw = ROOT / "raw" / sample
    router = json.loads((raw / "router.json").read_text())
    types = json.loads((raw / "types.json").read_text())
    api = router["lean_api_id"]
    if not re.fullmatch("[A-Za-z][A-Za-z0-9_]*", api) or types["lean_api_id"] != api:
        raise ValueError("invalid P2/P5 contract")
    if hashlib.sha256((raw / "facts.json").read_bytes()).hexdigest() != types["facts_sha256"]:
        raise ValueError("stale P2 contract, regenerate types from facts")
    start = time.monotonic()
    tree = frontend(raw / "source", classpath)
    lowerer = Lowerer(tree["classes"], types)
    translated, results = [], []
    for h in router["handlers"]:
        entry = {k: h[k] for k in ("endpoint", "lean", "consumes", "file", "lines")}
        results.append(entry)
        try:
            ops = lowerer.lower(h)
        except Unsupported as exc:
            entry.update(status="unsupported", reason=str(exc), source=exc.file or h["file"],
                         line=exc.line or h["lines"][0])
        else:
            entry.update(status="generated", operations=ops)
            translated.append((h, ops))
    out.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix=sample + "-", dir=out))
    if save_ast:
        dump(workspace / "ast.json", tree)
    if translated:
        prepare(workspace, raw, router, translated)
    report = {
        "track": "transpiler", "version": 2, "sample": sample,
        "source_sha256": source_digest(raw / "source"), "facts_sha256": types["facts_sha256"],
        "targets": len(results), "generated": len(translated), "unsupported": len(results) - len(translated),
        "translation_seconds": round(time.monotonic() - start, 4),
        "frontend": tree["metrics"], "handlers": results, "p6": "not_run",
        "assumptions": types["assumptions"] + [
            "One @Service per injected interface. Only explicitly modeled filters, advice and converters.",
            "JSON request/response domain. CORS, content negotiation and transport headers out of scope.",
            "Non-null lists, value strings, non-null boxed parameters. Decimal integers, UTC milliseconds.",
            "Implicit MapStruct mapping with Jackson NON_NULL for mapped DTOs. Lombok default getters.",
            "For entity projections, use JavaBean getters, P2 foreign keys and table order for collections.",
            "SELECT uses exact string equality. No database errors. Oracle.now fixes the advice timestamp.",
            "Unadvised errors have empty bodies. No claim of full Spring HTTP equivalence.",
        ] if translated else [],
    }
    dump(workspace / "report.json", report)
    if translated and check:
        result = subprocess.run([sys.executable, str(HERE / "check.py"), "--workspace", str(workspace),
                                 "--raw", sample], env=lake_env())
        evidence = workspace / "raw" / sample / "check.json"
        if evidence.exists():
            checks = json.loads(evidence.read_text())
            passed = (result.returncode == 0 and checks["ok"] and not checks["stub"]
                      and len(checks["smoke"]) == len(translated) and "smoke_error" not in checks)
            report["p6"] = "passed" if passed else "failed"
        else:
            report["p6"] = "error"
        dump(workspace / "report.json", report)
    return workspace, report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", required=True, action="append", help="P2/P5 sample name (repeatable)")
    p.add_argument("--out", type=Path, default=ROOT / "pipeline/out/transpiler",
                   help="parent directory for a fresh workspace per run")
    p.add_argument("--classpath", help="optional javac classpath, annotation processors disabled")
    p.add_argument("--save-ast", action="store_true")
    p.add_argument("--no-check", action="store_true", help="generate only, skip P6")
    p.add_argument("--require-all", action="store_true", help="fail if any handler is declined")
    args = p.parse_args()
    ok = True
    for sample in args.raw:
        try:
            path, report = run(sample, args.out, args.classpath, not args.no_check, args.save_ast)
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            print(f"{sample}: {error}", file=sys.stderr)
            ok = False
            continue
        metrics = report["frontend"]
        print(f"{sample}: generated {report['generated']}/{report['targets']}, "
              f"unsupported {report['unsupported']}, P6 {report['p6']}\n  {path / 'report.json'}")
        if metrics["analysis_errors"]:
            print(f"  Partial javac attribution across sample: {metrics['unresolved_calls']}/{metrics['calls']} "
                  "unresolved method calls. See report assumptions.")
        for h in report["handlers"]:
            if h["status"] == "unsupported":
                print(f"  {h['lean']} ({h['endpoint']}): {h['reason']}")
        if (not report["generated"] or report["p6"] in ("failed", "error")
                or args.require_all and report["unsupported"]):
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
