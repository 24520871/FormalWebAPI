#!/usr/bin/env python3
"""P3 — hidden behaviour of a sample (Model 1, session B: never sees the Spec) -> raw/<sample>/hidden.json.

The model gets the module's OpenAPI operations, a compact view of facts.json (P1), the State field names
(types.json, P2), the handler names (router.json, P5) and every source file with line numbers, and returns JSON in
the `hidden/v1` schema (pipeline/prompts/hidden_behavior.md). The answer is validated by code:
  * schema: required keys, types, allowed values, statuses 100..599;
  * against the sample: every handler of router.json covered exactly once with its endpoint id; state targets are
    State fields of types.json; evidence points at an existing file and line (or `framework`, 0);
    dependency corrections name existing files.
Validation errors are sent back to the model for at most `generation.max_repair_rounds` rounds.

Isolation (CLAUDE.md §3): the messages must not contain the sample's Spec.lean, nor the `suggested_properties`
of dataset_selection/workflows.csv (spec hints). `--dry-run` builds and checks the messages without calling a model.

Usage:
  python pipeline/scripts/hidden.py --raw blogapi-AlbumController --dry-run
  python pipeline/scripts/hidden.py --raw blogapi-AlbumController            # needs 9router + NINEROUTER_API_KEY
  python pipeline/scripts/hidden.py --raw blogapi-AlbumController --validate path/to/hidden.json
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

SCHEMA = "hidden/v1"
ENUMS = {
    "mechanism": {"none", "annotation", "filter", "framework_config", "code", "unknown"},
    "check_kind": {"auth", "role", "binding", "validation", "lookup", "ownership", "business", "other"},
    "status_source": {"handler", "exception_handler", "response_status", "framework_default"},
    "op": {"read", "insert", "update", "delete"},
    "external_kind": {"time", "random", "uuid", "http", "file", "email", "other"},
    "modelled_as": {"oracle", "out_of_scope", "assumption"},
    "global_kind": {"exception_mapping", "validation", "cascade", "unique", "default_value", "transaction",
                    "security_filter", "other"},
    "action": {"add", "remove"},
    "edge_kind": {"calls", "uses_type", "secured_by"},
}


# ---------------------------------------------------------------- inputs

class Sample:
    def __init__(self, sample: str, raw_root: Path | None = None):
        self.id = sample
        self.dir = (raw_root or ROOT / "raw") / sample
        rd = lambda n: json.loads((self.dir / n).read_text(encoding="utf-8"))
        for n in ("facts.json", "types.json", "router.json"):
            if not (self.dir / n).exists():
                sys.exit(f"{self.dir / n} missing: run P1 (facts.py), P2 (gen_types.py) and P5 (gen_router.py) first")
        self.facts, self.types, self.router = rd("facts.json"), rd("types.json"), rd("router.json")
        self.api = self.router["lean_api_id"]
        self.manifest = rd("manifest.json") if (self.dir / "manifest.json").exists() else None
        self.app = self.facts.get("app")
        oas = sorted(self.dir.glob("openapi.*"))
        self.openapi = oas[0].read_text(encoding="utf-8") if oas else ""
        self.sources = {("source/" + p.relative_to(self.dir / "source").as_posix()): p.read_text(encoding="utf-8", errors="replace")
                        for p in sorted((self.dir / "source").rglob("*")) if p.is_file()}
        self.state_fields = list(self.types["state"].keys())
        self.handlers = self.router["handlers"]

    def source_key(self, file_in_facts: str) -> str:
        return "source/" + file_in_facts if not file_in_facts.startswith("source/") else file_in_facts


def compact_facts(s: Sample) -> dict:
    f = s.facts
    sk = s.source_key
    eps = []
    for e in f["endpoints"]:
        sel = e.get("selection") or {}
        mp = e.get("mapping") or {}
        eps.append({
            "endpoint": e["id"],
            "handler_source": f"{sk(e['handler']['file'])}:{e['handler']['lines'][0]}-{e['handler']['lines'][1]}",
            "java_method": e["handler"].get("method"),
            "params": [{k: p[k] for k in ("name", "type", "source", "annotations") if p.get(k)} for p in mp.get("params", [])],
            "annotations": mp.get("annotations", []), "consumes": mp.get("consumes", []),
            "state_access": [{k: a[k] for k in ("target", "kind", "methods", "ops", "mode") if k in a} for a in e.get("state_access", [])],
            "writes_state": e.get("writes_state"),
            **({"dataset_selection_hints": {k: sel[k] for k in ("requires_auth", "auth_location", "auth_evidence",
                                                               "ownership_check", "constraints", "state_changing") if sel.get(k)}}
               if sel else {}),
            "hard_reasons": e.get("hard_reasons", []),
        })
    return {
        "endpoints": eps,
        "files": [{"file": sk(n["file"]), "kind": n["kind"], "type": n["type"]} for n in f["nodes"]],
        # grouped by source file to keep the prompt small: {from: ["calls -> to (read)", ...]}
        "edges_by_file": {frm: [f"{x['kind']} -> {sk(x['to'])}" + (f" ({x['access']['mode']})" if "access" in x else "")
                                for x in f["edges"] if sk(x["from"]) == frm]
                          for frm in sorted({sk(x["from"]) for x in f["edges"]})},
        "units": [{"id": u["id"], "files": [sk(x) for x in u["files"]], "kinds": u["kinds"], "depends_on": u["depends_on"]}
                  for u in f["units"]],
        "repositories": {k: {"entity": v["entity"], "custom_methods": [
            {m_k: m[m_k] for m_k in ("name", "query", "derived", "modifying") if m_k in m} for m in v["custom_methods"]]}
            for k, v in f["repositories"].items()},
        "in_memory_stores": f["in_memory_stores"],
        "exceptions": {k: {x: v[x] for x in ("extends", "response_status") if x in v} for k, v in f["exceptions"].items()},
        "exception_handlers": [{"file": sk(h["file"]), "class": h["class"], "handlers": h["handlers"]} for h in f["exception_handlers"]],
        "security_configs": [{"file": sk(x["file"]), "class": x["class"]} for x in f["security_configs"]],
        "oracles": [{"kind": o["kind"], "file": sk(o["file"]), "line": o["line"], "text": o["text"]} for o in f["oracles"]],
        "warnings": f["warnings"],
    }


def numbered(text: str) -> str:
    lines = text.splitlines()
    w = len(str(len(lines)))
    return "\n".join(f"{i:>{w}}| {ln}" for i, ln in enumerate(lines, 1))


def user_message(s: Sample) -> str:
    parts = [f"# Sample: {s.id}  (Lean namespace `WebApiBench.{s.api}`)", "",
             "## OpenAPI operations of the module", "```json", s.openapi.strip(), "```", "",
             "## facts (machine-extracted, may be wrong)", "```json",
             "{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}"
                                for k, v in compact_facts(s).items()) + "\n}", "```", "",
             "## State fields", "```json",
             json.dumps({k: v for k, v in s.types["state"].items()}, ensure_ascii=False, indent=1), "```", "",
             "## Handlers (endpoint id -> Lean handler name; cover every one)", "```json",
             json.dumps([{"endpoint": h["endpoint"], "handler": h["lean"], "java_method": h["java_method"]}
                         for h in s.handlers], ensure_ascii=False, indent=1), "```", "",
             "## Source files (line-numbered)"]
    for k, txt in s.sources.items():
        lang = "kotlin" if k.endswith(".kt") else "java" if k.endswith(".java") else ""
        parts += [f"### {k}", f"```{lang}", numbered(txt), "```"]
    return "\n".join(parts) + "\n"


def prompt_text(name: str) -> tuple[str, str]:
    t = (ROOT / "pipeline" / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    m = re.search(r"prompt_version:\s*(\S+)", t)
    return t, (m.group(1) if m else name)


def build_messages(s: Sample) -> tuple[list[dict], str]:
    sys_prompt, version = prompt_text("hidden_behavior")
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_message(s)}], version


def forbidden_texts(s: Sample) -> dict[str, str]:
    """Texts session B must never see: the sample's Spec and the spec hints of dataset_selection."""
    out = {}
    spec = ROOT / "WebApiBench" / s.api / "Spec.lean"
    if spec.exists():
        out["Spec.lean"] = spec.read_text(encoding="utf-8")
    wf = ROOT / "dataset_selection" / "workflows.csv"
    if wf.exists() and s.app:
        with open(wf, encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            if r.get("app") == s.app:
                for i, prop in enumerate(p.strip() for p in r.get("suggested_properties", "").split(";")):
                    if len(prop) > 20:               # short fragments would match innocent text
                        out[f"workflows.csv {r['workflow_id']} suggested_properties[{i}]"] = prop
    return out


def assert_isolated(messages: list[dict], forbidden: dict[str, str]) -> None:
    blob = "\n".join(m["content"] for m in messages)
    for label, text in forbidden.items():
        if text and text.strip() and text.strip() in blob:
            raise AssertionError(f"isolation violated: {label} leaked into session B (P3)")


# ---------------------------------------------------------------- validation

def validate(h, s: Sample) -> list[str]:
    errs = []
    E = errs.append

    def evidence(ev, where):
        if not isinstance(ev, dict) or not isinstance(ev.get("file"), str) or not isinstance(ev.get("line"), int):
            E(f"{where}: evidence must be {{file: str, line: int}}")
            return
        if ev["file"] == "framework":
            if ev["line"] != 0:
                E(f"{where}: framework evidence must have line 0")
            return
        src = s.sources.get(ev["file"])
        if src is None:
            E(f"{where}: evidence file {ev['file']!r} is not one of the given source files")
        elif not 1 <= ev["line"] <= len(src.splitlines()):
            E(f"{where}: line {ev['line']} is outside {ev['file']} (1..{len(src.splitlines())})")

    def status(v, where, optional=False):
        if v is None and optional:
            return
        if not isinstance(v, int) or isinstance(v, bool) or not 100 <= v <= 599:
            E(f"{where}: status must be an integer 100..599, got {v!r}")

    def enum(v, key, where):
        if v not in ENUMS[key]:
            E(f"{where}: {v!r} is not one of {sorted(ENUMS[key])}")

    def string(v, where):
        if not isinstance(v, str) or not v.strip():
            E(f"{where}: must be a non-empty string")

    if not isinstance(h, dict):
        return ["top level must be a JSON object"]
    if h.get("schema") != SCHEMA:
        E(f"schema must be {SCHEMA!r}")
    for k in ("endpoints", "global", "dependency_corrections", "assumptions"):
        if not isinstance(h.get(k), list):
            E(f"`{k}` must be a list")
    if errs:
        return errs
    by_handler = {x["lean"]: x for x in s.handlers}
    ep_ids = {x["endpoint"] for x in s.handlers}
    seen = []
    for i, ep in enumerate(h["endpoints"]):
        w = f"endpoints[{i}]"
        if not isinstance(ep, dict):
            E(f"{w}: must be an object")
            continue
        hn = ep.get("handler")
        if hn not in by_handler:
            E(f"{w}: handler {hn!r} is not one of {sorted(by_handler)}")
        else:
            seen.append(hn)
            if ep.get("endpoint") != by_handler[hn]["endpoint"]:
                E(f"{w}: endpoint must be {by_handler[hn]['endpoint']!r} for handler {hn!r}")
            w = f"endpoints[{hn}]"
        a = ep.get("auth")
        if not isinstance(a, dict):
            E(f"{w}.auth: must be an object")
        else:
            if a.get("required") not in (True, False, "unknown"):
                E(f"{w}.auth.required: must be true, false or \"unknown\"")
            enum(a.get("mechanism"), "mechanism", f"{w}.auth.mechanism")
            if not isinstance(a.get("roles", []), list) or not all(isinstance(r, str) for r in a.get("roles", [])):
                E(f"{w}.auth.roles: must be a list of strings")
            status(a.get("unauthenticated_status"), f"{w}.auth.unauthenticated_status", optional=True)
            status(a.get("forbidden_status"), f"{w}.auth.forbidden_status", optional=True)
            if not isinstance(a.get("evidence", []), list):
                E(f"{w}.auth.evidence: must be a list")
            for j, ev in enumerate(a.get("evidence", []) or []):
                evidence(ev, f"{w}.auth.evidence[{j}]")
        for key, fields in (("checks_in_order", ("kind", "condition", "evidence")),
                            ("status_codes", ("status", "when", "source", "evidence")),
                            ("state_effects", ("target", "op", "indirect", "evidence")),
                            ("external", ("kind", "modelled_as", "evidence"))):
            items = ep.get(key)
            if not isinstance(items, list):
                E(f"{w}.{key}: must be a list")
                continue
            for j, it in enumerate(items):
                ww = f"{w}.{key}[{j}]"
                if not isinstance(it, dict):
                    E(f"{ww}: must be an object")
                    continue
                for fld in fields:
                    if fld not in it:
                        E(f"{ww}: missing `{fld}`")
                if "evidence" in it:
                    evidence(it["evidence"], ww)
                if key == "checks_in_order":
                    enum(it.get("kind"), "check_kind", f"{ww}.kind")
                    string(it.get("condition"), f"{ww}.condition")
                    if "status" in it:
                        status(it["status"], f"{ww}.status")
                elif key == "status_codes":
                    status(it.get("status"), f"{ww}.status")
                    enum(it.get("source"), "status_source", f"{ww}.source")
                    string(it.get("when"), f"{ww}.when")
                elif key == "state_effects":
                    if it.get("target") not in s.state_fields:
                        E(f"{ww}.target: {it.get('target')!r} is not a State field {s.state_fields}")
                    enum(it.get("op"), "op", f"{ww}.op")
                    if not isinstance(it.get("indirect"), bool):
                        E(f"{ww}.indirect: must be a boolean")
                else:
                    enum(it.get("kind"), "external_kind", f"{ww}.kind")
                    enum(it.get("modelled_as"), "modelled_as", f"{ww}.modelled_as")
    missing = [x for x in by_handler if x not in seen]
    dups = sorted({x for x in seen if seen.count(x) > 1})
    if missing:
        E(f"endpoints: handlers not covered: {missing}")
    if dups:
        E(f"endpoints: handlers listed more than once: {dups}")
    for i, g in enumerate(h["global"]):
        w = f"global[{i}]"
        if not isinstance(g, dict):
            E(f"{w}: must be an object")
            continue
        enum(g.get("kind"), "global_kind", f"{w}.kind")
        string(g.get("description"), f"{w}.description")
        bad = [x for x in g.get("affects", []) if x not in ep_ids]
        if not isinstance(g.get("affects", []), list) or bad:
            E(f"{w}.affects: unknown endpoint ids {bad}")
        if g.get("status") is not None:
            status(g["status"], f"{w}.status")
        if "evidence" not in g:
            E(f"{w}: missing `evidence`")
        else:
            evidence(g["evidence"], w)
    for i, d in enumerate(h["dependency_corrections"]):
        w = f"dependency_corrections[{i}]"
        if not isinstance(d, dict):
            E(f"{w}: must be an object")
            continue
        enum(d.get("action"), "action", f"{w}.action")
        enum(d.get("kind"), "edge_kind", f"{w}.kind")
        for k in ("from", "to"):
            if d.get(k) not in s.sources:
                E(f"{w}.{k}: {d.get(k)!r} is not one of the given source files")
    if not all(isinstance(x, str) for x in h["assumptions"]):
        E("assumptions: must be a list of strings")
    return errs


def extract_json(text: str):
    blocks = re.findall(r"```json\s*\n(.*?)```", text, flags=re.S)
    raw = blocks[-1] if blocks else text
    return json.loads(raw)


# ---------------------------------------------------------------- run

def estimate_tokens(chars: int) -> int:
    """Rough estimate (no tokenizer dependency): ~3.5 characters per token for code + JSON."""
    return int(chars / 3.5)


def run(sample: str, cfg_path: Path, dry_run: bool, raw_root: Path | None = None) -> int:
    s = Sample(sample, raw_root)
    messages, version = build_messages(s)
    assert_isolated(messages, forbidden_texts(s))
    chars = sum(len(m["content"]) for m in messages)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log_dir = ROOT / "pipeline" / "logs" / sample
    log_dir.mkdir(parents=True, exist_ok=True)
    if dry_run:
        p = log_dir / "hidden_prompt.dryrun.md"
        p.write_text("\n\n".join(f"<!-- {m['role']} -->\n{m['content']}" for m in messages), encoding="utf-8")
        print(f"{sample}: dry-run OK ({version}); isolation guard passed; {len(s.sources)} source files; "
              f"{chars} chars ≈ {estimate_tokens(chars)} input tokens (estimate) -> {p.relative_to(ROOT)}")
        return 0
    import convert                                       # reuse the gateway client, logging and usage counting
    cfg = convert.load_config(cfg_path)
    llm = convert.LLM(cfg, log_dir / f"{stamp}_hidden.jsonl")
    model = cfg["models"]["model1"]
    usage = convert.Usage()
    rounds, errors, hidden = 0, ["no answer"], None
    msgs = list(messages)
    while True:
        text = llm.chat(model, msgs, usage, "hidden" if rounds == 0 else f"hidden_repair_{rounds}")
        try:
            hidden = extract_json(text)
            errors = validate(hidden, s)
        except (json.JSONDecodeError, ValueError) as ex:
            hidden, errors = None, [f"answer is not valid JSON: {ex}"]
        if not errors or rounds >= cfg["generation"]["max_repair_rounds"]:
            break
        rounds += 1
        msgs = msgs + [{"role": "assistant", "content": text},
                       {"role": "user", "content": "The JSON does not validate:\n- " + "\n- ".join(errors[:60]) +
                        "\nReturn the full corrected JSON in one ```json block."}]
        assert_isolated(msgs, forbidden_texts(s))
    out = {"schema": SCHEMA, **(hidden or {}),
           "provenance": {"prompt_version": version, "model_requested": model, "model_answered": sorted(usage.models),
                          "temperature": cfg["generation"]["temperature"], "repair_rounds": rounds,
                          "tokens": {"prompt": usage.prompt, "completion": usage.completion},
                          "valid": not errors, "validation_errors": errors, "generated_at": stamp,
                          "inputs": {"facts_version": s.facts.get("facts_version"),
                                     "types_version": s.types.get("types_version"),
                                     "router_version": s.router.get("router_version")}}}
    (s.dir / "hidden.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{sample}: hidden.json {'valid' if not errors else 'INVALID'} after {rounds} repair rounds; "
          f"tokens {usage.prompt}+{usage.completion}")
    return 0 if not errors else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", required=True, action="append", help="sample id under raw/ (repeatable)")
    ap.add_argument("--config", default=str(ROOT / "pipeline" / "config.yaml"))
    ap.add_argument("--dry-run", action="store_true", help="build and check the prompt; no model call")
    ap.add_argument("--validate", help="validate this hidden.json against the sample instead of generating")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg = Path(args.config)
    if not cfg.exists():
        cfg = ROOT / "pipeline" / "config.example.yaml"
    rc = 0
    for s in args.raw:
        if args.validate:
            errs = validate(json.loads(Path(args.validate).read_text(encoding="utf-8")), Sample(s))
            print(f"{s}: {args.validate}: {'valid' if not errs else f'{len(errs)} errors'}")
            for e in errs:
                print("  -", e)
            rc |= bool(errs)
        else:
            rc |= run(s, cfg, args.dry_run)
    sys.exit(rc)


if __name__ == "__main__":
    main()
