#!/usr/bin/env python3
"""P0 — package one controller module from WFD/EMB into a self-contained sample samples/<app>-<Controller>/.

Deterministic, no LLM. Files are copied verbatim (no edits), so line numbers match upstream.

  samples/<sample>/
    source/<path relative to the app's source_dir>   slice files of the module's endpoints (whole files)
                                                     + app-wide exception handlers and security configs
    openapi.json        upstream OpenAPI restricted to the module's operations (+ referenced components)
    LICENSE             upstream license file, if found
    manifest.json       machine-readable: endpoints (+ selection metadata), files + sha256, source commit
    PROVENANCE.md       human-readable provenance
    facts.json          P1 run on the packaged sample (benchmarks/wfd/scripts/facts.py)

Which files to include is decided by P1 (facts.py) run on the full EMB app: every file in the union of the
endpoints' slices, plus exception handlers / security configs found anywhere in the app (they are global
and usually missing from raw_slices).

Usage:
  python benchmarks/wfd/scripts/package.py --module blogapi:AlbumController --emb D:/.../EMB [--force]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
WFD = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import facts as P1          # noqa: E402
import jslice as J          # noqa: E402

P0_VERSION = "package/v1"
DS = WFD / "selection"
HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
SELECTION_DROP = {"slice_files"}      # long and recomputed by P1; everything else is kept


def sha256(p: Path) -> str:
    """sha256 of the content with line endings normalised to LF, so the value does not depend on
    core.autocrlf of the EMB checkout or of this repo's checkout."""
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def git(emb: str, *args) -> str | None:
    try:
        return subprocess.run(["git", "-C", emb, *args], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


def camel(s: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^0-9A-Za-z]+", s) if p)


# ---------------------------------------------------------------- OpenAPI

def refs_in(obj) -> set[str]:
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "$ref" and isinstance(v, str) and v.startswith("#/"):
                out.add(v)
            else:
                out |= refs_in(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= refs_in(v)
    return out


def resolve(doc, ref: str):
    node = doc
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def filter_openapi(doc: dict, ops: list[tuple[str, str]]) -> tuple[dict, list[str]]:
    """Keep only the given (METHOD, path) operations and the components they reference (transitively)."""
    keep = {}
    missing = []
    for method, path in ops:
        item = doc.get("paths", {}).get(path)
        if not item or method.lower() not in item:
            missing.append(f"{method} {path}")
            continue
        dst = keep.setdefault(path, {k: v for k, v in item.items() if k not in HTTP_METHODS})
        dst[method.lower()] = item[method.lower()]
    out = {k: v for k, v in doc.items() if k not in ("paths", "components", "definitions")}
    out["paths"] = keep
    # transitive $ref closure (OpenAPI 3 components / Swagger 2 definitions, parameters, responses)
    todo, seen = set(refs_in(keep)) | refs_in(out.get("security", [])), set()
    while todo:
        r = todo.pop()
        if r in seen:
            continue
        seen.add(r)
        todo |= refs_in(resolve(doc, r)) - seen
    for r in sorted(seen):
        node = resolve(doc, r)
        if node is None:
            continue
        parts = r[2:].split("/")
        cur = out
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = node
    # security schemes are referenced by name, not by $ref
    comps = doc.get("components", {})
    if "securitySchemes" in comps:
        out.setdefault("components", {})["securitySchemes"] = comps["securitySchemes"]
    if "securityDefinitions" in doc:
        out["securityDefinitions"] = doc["securityDefinitions"]
    return out, missing


# ---------------------------------------------------------------- main

def package(module: str, emb: str, force: bool, out_dir: Path | None = None) -> Path:
    app, controller = module.split(":", 1)
    emb = os.path.abspath(emb)
    apps = {a["app"]: a for a in csv.DictReader(open(DS / "apps.csv", encoding="utf-8-sig"))}
    app_all = {a["app"]: a for a in json.load(open(DS / "archive_full" / "_apps.json", encoding="utf-8"))}
    if app not in app_all:
        sys.exit(f"unknown app {app}")
    sdir = app_all[app]["source_dir"].rstrip("/")
    lic = apps.get(app, {})
    sample = f"{app}-{controller}"
    out = (out_dir or WFD / "samples") / sample
    if out.exists():
        if not force:
            sys.exit(f"{out} exists; pass --force to rebuild it")
        shutil.rmtree(out)
    warnings = []

    # 1. P1 on the full upstream app decides which files belong to the module
    full = P1.build(SimpleNamespace(module=module, emb=emb, raw=None, controller=None, out=None))
    roles = {n["file"]: n["kind"] for n in full["nodes"]}
    for h in full["exception_handlers"]:
        roles.setdefault(h["file"], "exception_handler")
    for s in full["security_configs"]:
        roles.setdefault(s["file"], "security_config")

    def rel(p: str) -> str:
        return p[len(sdir) + 1:] if p.startswith(sdir + "/") else p

    # 2. copy files verbatim
    files = []
    for up in sorted(roles):
        src = Path(J.lp(os.path.join(emb, up)))
        dst = out / "source" / rel(up)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        loc = sum(1 for ln in dst.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
        files.append({"path": "source/" + rel(up), "from": up, "role": roles[up], "sha256_lf": sha256(dst),
                      "git_blob": git(emb, "rev-parse", f"HEAD:{up}"), "loc": loc})

    # 3. OpenAPI restricted to the module's operations
    rows = [r for r in P1.load_endpoint_rows(app)
            if re.search(r"controller \S*/" + re.escape(controller) + r"\.(java|kt):", r["source_files"])]
    oas_src = next((p for p in (Path(emb) / "openapi" / f"{app}.json", Path(emb) / "openapi" / f"{app}.yaml") if p.exists()), None)
    oas_info = None
    if oas_src and oas_src.suffix == ".json":
        doc = json.load(open(oas_src, encoding="utf-8"))
        sub, missing = filter_openapi(doc, [(r["method"], r["path"]) for r in rows])
        (out / "openapi.json").write_text(json.dumps(sub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if missing:
            warnings.append("operations not found in upstream OpenAPI: " + ", ".join(missing))
        oas_info = {"from": f"openapi/{oas_src.name}", "operations": sum(len([m for m in v if m in HTTP_METHODS]) for v in sub["paths"].values()),
                    "sha256_lf_upstream": sha256(oas_src), "git_blob": git(emb, "rev-parse", f"HEAD:openapi/{oas_src.name}")}
    else:
        warnings.append(f"no JSON OpenAPI for {app} under {emb}/openapi (YAML not supported yet)")

    # 4. upstream license
    lic_path = lic.get("license_evidence") or ""
    if lic_path and (Path(emb) / lic_path).is_file():
        shutil.copyfile(Path(emb) / lic_path, out / "LICENSE")
    else:
        warnings.append("upstream license file not found; check before publishing")
    if re.search(r"GPL", lic.get("license", ""), re.I):
        warnings.append(f"copyleft license ({lic.get('license')}): redistribution of this sample must keep the license")

    # 5. manifest
    full_by_id = {e["id"]: e for e in full["endpoints"]}
    endpoints = []
    for r in rows:
        m = re.search(r"controller (\S+):(\d+)-(\d+)", r["source_files"])
        eid = f"{r['method']} {r['path']}"
        fe = full_by_id.get(eid, {})
        endpoints.append({
            "id": eid, "method": r["method"], "path": r["path"], "operation_id": r["operation_id"],
            "handler": {"file": "source/" + rel(m.group(1)), "method": r["handler"], "lines": [int(m.group(2)), int(m.group(3))]},
            "slice_loc_upstream": fe.get("slice", {}).get("loc"),
            "selection": {k: v for k, v in r.items() if k not in SELECTION_DROP},
        })
    commit = git(emb, "rev-parse", "HEAD")
    dirty = bool(git(emb, "status", "--porcelain", "--", sdir, "openapi"))
    if dirty:
        warnings.append("EMB working tree has local changes under the app or openapi/: files may differ from the commit")
    manifest = {
        "p0_version": P0_VERSION,
        "sample_id": sample,
        "lean_api_id": camel(sample),
        "app": app, "controller": controller,
        "language": rows[0]["language"], "framework": rows[0]["framework"],
        "source": {"dataset": "WebFuzzing/Dataset (WFD, formerly EMB)", "repo_url": git(emb, "remote", "get-url", "origin"),
                   "commit": commit, "dirty": dirty, "source_dir": sdir},
        "license": {"name": lic.get("license"), "verified": lic.get("license_verified"), "file": lic_path or None},
        "openapi": oas_info,
        "endpoints": endpoints,
        "files": files,
        "total_loc": sum(f["loc"] for f in files),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "warnings": warnings,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # 6. PROVENANCE.md
    by_role = {}
    for f in files:
        by_role.setdefault(f["role"], []).append(f)
    lines = [
        f"# Provenance: {sample}",
        f"- Dataset: {manifest['source']['dataset']}, {manifest['source']['repo_url']}, commit `{commit}`"
        + (" (working tree had local changes)" if dirty else ""),
        f"- App: `{app}`, source dir `{sdir}` -> `source/` (paths kept relative to the source dir; tests excluded)",
        f"- Module: controller `{controller}`, {len(endpoints)} endpoints ({rows[0]['language']}, {rows[0]['framework']})",
        f"- Files: {len(files)} copied verbatim, unmodified ({manifest['total_loc']} non-blank lines); upstream git blob id "
        "and sha256 (LF-normalised) per file in `manifest.json`",
        *[f"  - {role}: {len(fs)}" for role, fs in sorted(by_role.items())],
        "- Selection of files: union of the endpoints' slices computed by `benchmarks/wfd/scripts/facts.py` on the full app, "
        "plus app-wide exception handlers and security configs",
        (f"- OpenAPI: `{oas_info['from']}` -> `openapi.json`, restricted to the module's {oas_info['operations']} operations "
         "and the components they reference" if oas_info else "- OpenAPI: not available"),
        f"- Original project license: {lic.get('license') or 'unknown'}" + (f" (upstream `{lic_path}` copied to `LICENSE`)" if (out / 'LICENSE').exists() else ""),
        "- No `description.md` provided.",
        f"- Packaged by `benchmarks/wfd/scripts/package.py` ({P0_VERSION}) on {manifest['generated_at'][:10]}.",
    ]
    if warnings:
        lines += ["", "## Warnings", *[f"- {w}" for w in warnings]]
    (out / "PROVENANCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 7. P1 on the packaged sample
    facts = P1.build(SimpleNamespace(module=None, emb=None, raw=sample, controller=None, out=None, raw_root=out.parent))
    (out / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{sample}: {len(endpoints)} endpoints, {len(files)} files ({manifest['total_loc']} loc), "
          f"openapi ops={oas_info and oas_info['operations']}, {len(warnings)} P0 warnings, "
          f"{len(facts['warnings'])} P1 warnings -> {out}")
    return out


def main() -> None:
    if os.environ.get("PYTHONHASHSEED") != "0":          # same reproducibility rule as facts.py
        env = {**os.environ, "PYTHONHASHSEED": "0"}
        sys.exit(subprocess.run([sys.executable, "-X", "utf8", *sys.argv], env=env).returncode)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True, action="append", help="<app>:<ControllerClass> (repeatable)")
    ap.add_argument("--emb", default=os.environ.get("EMB_DIR"), help="WFD/EMB checkout (or env EMB_DIR)")
    ap.add_argument("--force", action="store_true", help="delete and rebuild samples/<sample>/ if it exists")
    ap.add_argument("--out-dir", help="parent directory for samples (default: samples/)")
    args = ap.parse_args()
    if not args.emb:
        sys.exit("--emb (or EMB_DIR) is required: OpenAPI, exception handlers and security configs come from the full app")
    for m in args.module:
        package(m, args.emb, args.force, Path(args.out_dir).resolve() if args.out_dir else None)


if __name__ == "__main__":
    main()
