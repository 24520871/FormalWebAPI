#!/usr/bin/env python3
"""P7 — one metadata row per sample for metadata/dataset.jsonl (pipeline v2). Reads artifacts only, no LLM.

Sources: raw/<sample>/{manifest,facts,types,router,hidden,translation,check}.json and the `spec` record passed by
convert.py (session A spec, Model 2 check, Theorem build). Everything needed to reproduce or audit the sample is
recorded: step versions, prompt versions, requested AND answered model ids, temperature, tokens per step, repair
rounds, error labels (docs/translation-design.md §6), ASSUMPTION / NOTE counts, P6 verdict, review fields.

Usage (inspect the row the current artifacts would give, without writing it):
  python pipeline/scripts/metadata.py --raw blogapi-AlbumController --preview
"""
from __future__ import annotations

import argparse
import collections as C
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
METADATA_VERSION = "metadata/v2"


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def build_row(sample: str, cfg: dict | None = None, spec: dict | None = None, raw_root: Path | None = None,
              offline: bool = False) -> dict:
    d = (raw_root or ROOT / "raw") / sample
    man, facts, types, router = (_load(d / n) for n in ("manifest.json", "facts.json", "types.json", "router.json"))
    hidden, trans, chk = (_load(d / n) for n in ("hidden.json", "translation.json", "check.json"))
    cfg = cfg or {}
    gen = cfg.get("generation", {})
    models = cfg.get("models", {})

    hp = (hidden or {}).get("provenance", {})
    p3 = {"present": hidden is not None, "valid": hp.get("valid"), "repair_rounds": hp.get("repair_rounds"),
          "tokens": hp.get("tokens"), "model_answered": hp.get("model_answered"),
          "prompt_version": hp.get("prompt_version"), "assumptions": len((hidden or {}).get("assumptions", []))}

    units = (trans or {}).get("units", [])
    status = C.Counter(u.get("status") or u.get("action") for u in units)
    labels = C.Counter(l for u in units for rnd in u.get("labels_per_round", [])[:-1] for l in rnd)
    final_labels = C.Counter(l for u in units if u.get("status") == "failed" for l in (u.get("labels_per_round") or [["?"]])[-1])
    tok_p4 = {"prompt": sum((u.get("tokens") or {}).get("prompt", 0) for u in units),
              "completion": sum((u.get("tokens") or {}).get("completion", 0) for u in units)}
    p4 = {"present": trans is not None,
          "units_total": len(units), "translated_ok": status.get("ok", 0), "skipped": status.get("skip", 0),
          "failed": status.get("failed", 0), "blocked": status.get("blocked", 0),
          "repair_rounds_total": sum(u.get("rounds", 0) for u in units),
          "error_labels_repaired": dict(labels), "error_labels_final": dict(final_labels),
          "tokens": tok_p4, "assumptions": sum(u.get("assumptions", 0) for u in units),
          "notes": sum(u.get("notes", 0) for u in units),
          "stubbed_handlers": (trans or {}).get("stubbed_handlers"),
          "model_answered": sorted({m for u in units for m in u.get("model_answered", [])}),
          "prompt_version": next((u["prompt_version"] for u in units if u.get("prompt_version")), None)}

    p6 = None
    if chk:
        p6 = {"ok": chk["ok"], "stub": chk["stub"], "axioms": chk["axioms"], "problems": chk["problems"],
              "smoke": [{"route": x["route"], "status": x["status"]} for x in chk["smoke"]],
              "assumptions_in_impl": chk.get("assumptions_in_impl"), "check_version": chk.get("check_version")}

    spec = spec or {}
    tokens = {"p3": p3["tokens"] or {"prompt": 0, "completion": 0}, "p4": tok_p4,
              "spec": spec.get("tokens", {"prompt": 0, "completion": 0}),
              "spec_check": spec.get("check_tokens", {"prompt": 0, "completion": 0})}
    tokens["total"] = {k: sum(v.get(k, 0) for v in tokens.values()) for k in ("prompt", "completion")}

    answered_m1 = sorted(set((p3["model_answered"] or []) + p4["model_answered"] + spec.get("model1_answered", [])))
    row = {
        "metadata_version": METADATA_VERSION, "pipeline_version": "v2",
        "api_id": sample, "lean_api_id": (router or {}).get("lean_api_id") or (man or {}).get("lean_api_id"),
        "timestamp": dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "offline_preview": offline,
        "source": ({"dataset": man["source"]["dataset"], "repo_url": man["source"]["repo_url"],
                    "commit": man["source"]["commit"], "app": man["app"], "controller": man["controller"],
                    "language": man["language"], "framework": man["framework"], "license": man["license"],
                    "endpoints": len(man["endpoints"]), "files": len(man["files"]), "total_loc": man["total_loc"]}
                   if man else {"note": "no manifest (sample packaged by hand)", "app": (facts or {}).get("app")}),
        "versions": {"facts": (facts or {}).get("facts_version"), "types": (types or {}).get("types_version"),
                     "router": (router or {}).get("router_version"), "check": (p6 or {}).get("check_version"),
                     "prompts": {"hidden_behavior": p3["prompt_version"], "impl_translator": p4["prompt_version"],
                                 "spec_writer": spec.get("spec_prompt_version"),
                                 "spec_checker": spec.get("check_prompt_version")}},
        "models": {"model1_requested": models.get("model1"), "model1_answered": answered_m1,
                   "model2_requested": models.get("model2"), "model2_answered": spec.get("model2_answered", [])},
        "temperature": gen.get("temperature"), "max_repair_rounds": gen.get("max_repair_rounds"),
        "harness": cfg.get("harness", {}),
        "p3": p3, "p4": p4, "p6": p6,
        "spec": {k: spec.get(k) for k in ("build", "repair_rounds", "forbidden")} if spec else None,
        "spec_check_verdict": spec.get("verdict"),
        "theorem_build": spec.get("theorem_build"),
        "tokens": tokens,
        # filled by people (CLAUDE.md §3: conflicts are decided by a reviewer)
        "review_status": "pending", "conflict": None, "false_theorem": None,
    }
    complete = bool(p3["valid"] and p4["present"] and p4["failed"] == 0 and p4["blocked"] == 0
                    and not p4["stubbed_handlers"] and p6 and p6["ok"] and not p6["stub"]
                    and spec.get("build") and spec.get("theorem_build"))
    row["machine_status"] = "complete" if complete else "incomplete"
    return row


def append_row(row: dict, dataset: Path) -> None:
    dataset.parent.mkdir(parents=True, exist_ok=True)
    with open(dataset, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", required=True, action="append")
    ap.add_argument("--preview", action="store_true", help="print the row; never written to metadata/dataset.jsonl")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.preview:
        sys.exit("rows are written by convert.py after a real run; use --preview to inspect")
    for s in args.raw:
        print(json.dumps(build_row(s, offline=True), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
