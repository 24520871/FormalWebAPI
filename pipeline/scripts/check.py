#!/usr/bin/env python3
"""P6 — machine checks of a sample's Lean files (no LLM). Writes raw/<sample>/check.json.

Checks, from cheap to strict:
  1. build      `lake build` of WebApiBench.<ApiId>.Types, .Impl.Handlers, .Impl.Router (errors are labelled
                with the error classes of docs/translation-design.md §6 where the message allows it)
  2. lexical    forbidden constructs in the sample's Lean sources, outside comments and strings:
                sorry, admit, axiom, partial, unsafe, opaque, noncomputable, panic!, native_decide, implemented_by,
                extern, IO, #eval, run_cmd, dbg_trace, ... (Theorem.lean is excluded: its `sorry` is by design)
  3. meta       inside Lean: `collectAxioms step` must be within {propext, Classical.choice, Quot.sound};
                no constant under `WebApiBench.<ApiId>` may be an axiom, opaque (how `partial def` compiles) or unsafe
  4. smoke      `step` evaluated from the empty State on one request per route (path parameters filled from the
                OpenAPI types, JSON body built from the request schema): must terminate (timeout) and return a status
                in 100..599. Informational: the status, and whether a GET changed the state.

`ok` is true when 1–3 pass and every smoke request returns a valid status. A stub Handlers.lean (P5) passes but
is reported as `stub: true`: it is not a translation.

Usage:
  python pipeline/scripts/check.py --raw blogapi-AlbumController
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from gen_router import STUB_MARK, VERBS, lean_str, segments, is_param   # noqa: E402

CHECK_VERSION = "check/v1"
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
FORBIDDEN = [
    ("sorry", r"\bsorry\b"), ("admit", r"\badmit\b"), ("axiom", r"\baxiom\b"), ("partial", r"\bpartial\b"),
    ("unsafe", r"\bunsafe\b"), ("opaque", r"\bopaque\b"), ("noncomputable", r"\bnoncomputable\b"),
    ("panic!", r"\bpanic!"), ("unreachable!", r"\bunreachable!"), ("native_decide", r"\bnative_decide\b"),
    ("implemented_by", r"\bimplemented_by\b"), ("extern", r"@\[\s*extern\b"), ("IO", r"\bIO\b"),
    ("#eval", r"#eval\b"), ("run_cmd", r"\brun_cmd\b"), ("initialize", r"\binitialize\b"),
    ("dbg_trace", r"\bdbg_?[tT]race"), ("unsafeCast", r"\bunsafeCast\b"), ("debug.skipKernelTC", r"skipKernelTC"),
    ("macro/elab/syntax", r"^\s*(macro|elab|syntax|macro_rules|elab_rules)\b"),
]
TIMEOUT = 600


# ---------------------------------------------------------------- lexical

def strip_lean(src: str) -> str:
    """Blank comments (incl. nested block comments), string and char literals; keep line layout."""
    out, i, n, depth = [], 0, len(src), 0
    while i < n:
        c, nxt = src[i], src[i + 1] if i + 1 < n else ""
        if depth == 0 and c == "-" and nxt == "-":
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif c == "/" and nxt == "-":
            depth += 1
            out.append("  ")
            i += 2
        elif depth and c == "-" and nxt == "/":
            depth -= 1
            out.append("  ")
            i += 2
        elif depth:
            out.append("\n" if c == "\n" else " ")
            i += 1
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append('"' + re.sub(r"[^\n]", " ", src[i + 1:j]) + '"')
            i = j + 1
        elif c == "'" and i + 2 < n and (src[i + 2] == "'" or (src[i + 1] == "\\" and i + 3 < n and src[i + 3] == "'")):
            j = src.find("'", i + 2 if src[i + 1] != "\\" else i + 3)
            out.append(" " * (j - i + 1))
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def lexical(files: list[Path]) -> list[dict]:
    hits = []
    for f in files:
        src = strip_lean(f.read_text(encoding="utf-8"))
        for no, line in enumerate(src.splitlines(), 1):
            for name, rx in FORBIDDEN:
                if re.search(rx, line):
                    hits.append({"file": f.relative_to(ROOT).as_posix(), "line": no, "construct": name})
    return hits


# ---------------------------------------------------------------- build

def label(msg: str) -> str:
    """Error classes of docs/translation-design.md §6, as far as a Lean message tells."""
    if re.search(r"unknown (identifier|constant|namespace)|unknown module|object file .* does not exist", msg):
        return "missing_dep"
    if re.search(r"missing cases|alternative .* has not been provided|non-exhaustive", msg):
        return "return_type_mismatch"
    if re.search(r"fail to show termination|failed to prove termination|structural recursion cannot be used", msg):
        return "syntax"           # totality problem; reported as a Lean (syntax/type) error
    return "syntax"


def build(module: str) -> dict:
    try:
        p = subprocess.run(["lake", "build", module], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"module": module, "ok": False, "errors": [{"file": "", "line": 0, "label": "syntax",
                                                             "message": f"build timed out after {TIMEOUT}s"}]}
    errs = []
    # lake: "error: <file>:<l>:<c>: <msg>"; lean: "<file>:<l>:<c>: error: <msg>"; message continues on
    # following lines until the next diagnostic / lake status line
    cont = r"((?:.*)(?:\n(?!(?:error|warning|info):|\S+\.lean:\d+:\d+:|✖|✔|⚠|trace:|Some required|- ).*)*)"
    rx = re.compile(r"^(?:error: (\S+\.lean):(\d+):(\d+): |(\S+\.lean):(\d+):(\d+): error: )" + cont, re.M)
    for m in rx.finditer(p.stdout + p.stderr):
        f, ln = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(5))
        msg = m.group(7).strip()
        if msg.startswith("Lean exited"):
            continue
        rel = re.sub(r"^(\.[\\/])+", "", f).replace("\\", "/")
        errs.append({"file": rel, "line": int(ln), "message": msg[:800], "label": label(msg)})
    return {"module": module, "ok": p.returncode == 0, "errors": errs,
            **({"log_tail": (p.stdout + p.stderr)[-2000:]} if p.returncode and not errs else {})}


# ---------------------------------------------------------------- smoke requests from OpenAPI

def resolve(doc, node):
    seen = 0
    while isinstance(node, dict) and "$ref" in node and seen < 20:
        cur = doc
        for part in node["$ref"][2:].split("/"):
            cur = cur.get(part, {}) if isinstance(cur, dict) else {}
        node, seen = cur, seen + 1
    return node if isinstance(node, dict) else {}


def example(doc, schema, depth=0):
    s = resolve(doc, schema)
    if "example" in s:
        return s["example"]
    if s.get("enum"):
        return s["enum"][0]
    t = s.get("type") or ("object" if "properties" in s else None)
    if depth > 4:
        return None
    if t == "object":
        return {k: example(doc, v, depth + 1) for k, v in sorted((s.get("properties") or {}).items())}
    if t == "array":
        return [example(doc, s.get("items", {}), depth + 1)]
    if t == "integer":
        return 1
    if t == "number":
        return 1
    if t == "boolean":
        return True
    if t == "string":
        return "abcdef"
    return None


def jval(v) -> str:
    if v is None:
        return "JVal.null"
    if isinstance(v, bool):
        return f"(JVal.bool {'true' if v else 'false'})"
    if isinstance(v, int):
        return f"(JVal.int ({v}))"
    if isinstance(v, float):
        s = repr(v)
        m, _, e = s.partition(".")
        return f"(JVal.num ({int(m + e)}) {len(e)})" if "e" not in s else "JVal.null"
    if isinstance(v, str):
        return f"(JVal.str {lean_str(v)})"
    if isinstance(v, list):
        return "(JVal.arr [" + ", ".join(jval(x) for x in v) + "])"
    if isinstance(v, dict):
        return "(JVal.obj [" + ", ".join(f"({lean_str(k)}, {jval(x)})" for k, x in v.items()) + "])"
    return "JVal.null"


def probe_requests(raw_dir: Path, routes: list[dict]) -> list[dict]:
    doc = {}
    for p in sorted(raw_dir.glob("openapi.*")):
        if p.suffix == ".json":
            doc = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for r in routes:
        op = (doc.get("paths", {}).get(r["path"]) or {}).get(r["verb"].lower(), {})
        params = {p.get("name"): resolve(doc, p) for p in op.get("parameters", []) if isinstance(p, dict)}
        params = {k: resolve(doc, v) for k, v in params.items()}
        segs = []
        for s in segments(r["path"]):
            if is_param(s):
                pt = resolve(doc, (params.get(s[1:-1]) or {}).get("schema", {})).get("type")
                segs.append("1" if pt in ("integer", "number") else "abcdef")
            else:
                segs.append(s)
        query = [(k, "1" if resolve(doc, v.get("schema", {})).get("type") in ("integer", "number") else "abcdef")
                 for k, v in params.items() if v.get("in") == "query" and v.get("required")]
        ct, body = None, None
        rb = resolve(doc, op.get("requestBody", {}))
        if rb.get("content"):
            ct = r["consumes"][0] if r.get("consumes") else ("application/json" if "application/json" in rb["content"]
                                                            else sorted(rb["content"])[0])
            sch = (rb["content"].get(ct) or next(iter(rb["content"].values()))).get("schema", {})
            body = example(doc, sch)
        elif r.get("consumes"):
            ct = r["consumes"][0]
        if r["verb"] in ("POST", "PUT", "PATCH") and ct is None:
            ct, body = "application/json", {}
        out.append({"route": f"{r['verb']} {r['path']}", "handler": r["handler"], "verb": r["verb"],
                    "path": "/" + "/".join(segs), "query": query, "contentType": ct, "body": body})
    return out


def lean_request(p: dict) -> str:
    fields = [f"method := .{VERBS[p['verb']]}", f"path := {lean_str(p['path'])}"]
    if p["query"]:
        fields.append("query := [" + ", ".join(f"({lean_str(k)}, {lean_str(v)})" for k, v in p["query"]) + "]")
    if p["contentType"]:
        fields.append(f"contentType := some {lean_str(p['contentType'])}")
    if p["body"] is not None:
        fields.append(f"body := some {jval(p['body'])}")
    return "{ " + ", ".join(fields) + " }"


def meta_script(api: str) -> str:
    ns = f"WebApiBench.{api}"
    L = ["import Lean", f"import {ns}.Impl.Router", "open Lean Elab Command WebApiBench", "",
         "#eval show CommandElabM Unit from do",
         "  let env ← getEnv",
         f"  let axs ← collectAxioms `{ns}.Impl.step",
         "  IO.println s!\"AXIOMS {axs.toList}\"",
         "  for (n, ci) in env.constants.toList do",
         "    -- skip compiler-generated auxiliaries (`_cstage1`, `_closed_3`, `_unsafe_rec`...): they are unsafe by",
         "    -- construction. A `partial def f` is still caught: `f` itself is an opaque constant.",
         f"    if (`{ns}).isPrefixOf n && !n.isInternal then",
         "      if ci.isUnsafe then IO.println s!\"META unsafe {n}\"",
         "      match ci with",
         "      | .axiomInfo _ => IO.println s!\"META axiom {n}\"",
         "      | .opaqueInfo _ => IO.println s!\"META opaque {n}\"",
         "      | _ => pure ()", ""]
    return "\n".join(L)


def smoke_script(api: str, probes: list[dict], progress: Path) -> str:
    """Progress goes to a file (flushed per line) so that a hanging route can be identified after a timeout."""
    ns = f"WebApiBench.{api}"
    L = [f"import {ns}.Impl.Router", "open WebApiBench", "",
         f"def probes : List (Nat × Request) := ["]
    for i, p in enumerate(probes):
        sep = "," if i < len(probes) - 1 else ""
        L.append(f"  ({i}, {lean_request(p)}){sep}  -- {p['route']}")
    L += ["]", "",
          "#eval show IO Unit from do",
          f"  let out ← IO.FS.Handle.mk {lean_str(progress.as_posix())} .write",
          "  for (i, r) in probes do",
          "    out.putStrLn s!\"START {i}\"",
          "    out.flush",
          f"    let s0 : {ns}.State := {{}}",
          f"    let (s1, resp) := {ns}.Impl.step s0 r",
          "    out.putStrLn s!\"SMOKE {i}\\t{resp.status}\\t{decide (s1 = s0)}\"",
          "    out.flush", ""]
    return "\n".join(L)


def kill_tree(p: subprocess.Popen) -> None:
    """Kill `lake` and the `lean` it started (subprocess timeouts only kill the direct child)."""
    import os
    import signal
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            p.kill()


def run_lean(script: str) -> tuple[str, int, bool]:
    """Run a Lean script with `lake env lean`. Returns (output, returncode, timed_out)."""
    import os
    with tempfile.NamedTemporaryFile("w", suffix=".lean", delete=False, encoding="utf-8") as tf:
        tf.write(script)
    kw = {} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(["lake", "env", "lean", tf.name], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", **kw)
    try:
        out, _ = p.communicate(timeout=TIMEOUT)
        return out, p.returncode, False
    except subprocess.TimeoutExpired:
        kill_tree(p)
        try:
            out, _ = p.communicate(timeout=30)
        except Exception:
            out = ""
        return out or "", -1, True
    finally:
        Path(tf.name).unlink(missing_ok=True)


# ---------------------------------------------------------------- main

def check(sample: str) -> dict:
    raw_dir = ROOT / "raw" / sample
    router = json.loads((raw_dir / "router.json").read_text(encoding="utf-8"))
    api = router["lean_api_id"]
    ldir = ROOT / "WebApiBench" / api
    report = {"check_version": CHECK_VERSION, "sample_id": sample, "lean_api_id": api,
              "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    hp = ldir / "Impl" / "Handlers.lean"
    report["stub"] = hp.exists() and STUB_MARK in hp.read_text(encoding="utf-8")
    # 1. build
    builds = [build(f"WebApiBench.{api}.{m}") for m in ("Types", "Impl.Handlers", "Impl.Router")]
    report["build"] = builds
    built = all(b["ok"] for b in builds)
    # 2. lexical (all sample sources except Theorem.lean)
    files = sorted(p for p in ldir.rglob("*.lean") if p.name != "Theorem.lean")
    report["lexical"] = lexical(files)
    report["assumptions_in_impl"] = sum(f.read_text(encoding="utf-8").count("ASSUMPTION:")
                                        for f in files if "Impl" in f.parts)
    # 3 + 4. meta and smoke (need a successful build)
    report["axioms"], report["meta"], report["smoke"] = None, [], []
    probes = probe_requests(raw_dir, router["routes"])
    if built:
        out, rc, to = run_lean(meta_script(api))
        am = re.search(r"^AXIOMS \[(.*)\]$", out, re.M)
        report["axioms"] = [a.strip() for a in am.group(1).split(",") if a.strip()] if am else None
        report["meta"] = re.findall(r"^META (.*)$", out, re.M)
        if am is None:
            report["meta_error"] = ("timeout" if to else out[-2000:])
        prog = Path(tempfile.gettempdir()) / f"webapibench_smoke_{api}.txt"
        prog.unlink(missing_ok=True)
        out, rc, to = run_lean(smoke_script(api, probes, prog))
        if prog.exists():
            out = prog.read_text(encoding="utf-8", errors="replace") + "\n" + out
            prog.unlink(missing_ok=True)
        by_route = {int(m.group(1)): (int(m.group(2)), m.group(3) == "true")
                    for m in re.finditer(r"^SMOKE (\d+)\t(\d+)\t(true|false)$", out, re.M)}
        started = [int(x) for x in re.findall(r"^START (\d+)$", out, re.M)]
        hung = started[-1] if to and started and started[-1] not in by_route else None
        for i, pr in enumerate(probes):
            st = by_route.get(i)
            report["smoke"].append({"route": pr["route"], "handler": pr["handler"], "request_path": pr["path"],
                                    "contentType": pr["contentType"], "status": st[0] if st else None,
                                    "state_unchanged": st[1] if st else None,
                                    **({"timeout": True} if i == hung else {})})
        if to:
            report["smoke_error"] = (f"timeout after {TIMEOUT}s" +
                                     (f" while evaluating route {probes[hung]['route']} ({probes[hung]['handler']})"
                                      if hung is not None else ""))
        elif rc != 0:
            report["smoke_error"] = out[-3000:]
    # verdict
    bad_axioms = sorted(set(report["axioms"] or []) - ALLOWED_AXIOMS)
    smoke_ok = built and all(s["status"] is not None and 100 <= s["status"] <= 599 for s in report["smoke"])
    report["problems"] = (
        [f"build failed: {b['module']}" for b in builds if not b["ok"]]
        + [f"forbidden `{h['construct']}` at {h['file']}:{h['line']}" for h in report["lexical"]]
        + [f"axiom used by step: {a}" for a in bad_axioms] + [f"constant: {m}" for m in report["meta"]]
        + ([] if smoke_ok or not built else ["smoke: some route did not return a status"])
        + [f"GET changed the state: {s['route']} (informational)" for s in report["smoke"]
           if s["route"].startswith("GET ") and s["state_unchanged"] is False])
    report["ok"] = built and not report["lexical"] and not bad_axioms and not report["meta"] and smoke_ok
    (raw_dir / "check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", required=True, action="append", help="sample id under raw/ (repeatable)")
    ap.add_argument("--timeout", type=int, default=TIMEOUT, help="seconds per Lean run (build, meta+smoke)")
    ap.add_argument("--workspace", type=Path, help="isolated Lake root containing raw/ and WebApiBench/")
    args = ap.parse_args()
    if args.workspace:
        globals()["ROOT"] = args.workspace.resolve()
    globals()["TIMEOUT"] = args.timeout
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    all_ok = True
    for s in args.raw:
        r = check(s)
        all_ok &= r["ok"]
        sm = ", ".join(f"{x['route']}→{x['status']}" for x in r["smoke"])
        print(f"{s}: {'OK' if r['ok'] else 'FAIL'}{' (stub handlers)' if r['stub'] else ''}; "
              f"axioms={r['axioms']}; smoke: {sm}")
        for pb in r["problems"]:
            print("  -", pb)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
