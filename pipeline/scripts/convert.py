#!/usr/bin/env python3
"""Phase-1 pipeline: raw/<api_id>/ -> Spec.lean, Impl.lean, check report, Theorem.lean, dataset.jsonl row.

Calls the 9router gateway directly (OpenAI-compatible); no agent harness.
Anti-bias rules (CLAUDE.md section 3) are enforced structurally:
  * session A (spec) and session B (impl) are independent API calls with separate message lists;
  * message builders take only what that session may see, and `assert_isolated` checks for leaks;
  * model 2 never receives Impl.lean.
Claude Code only wrote this script: Spec/Impl content comes from the models.

Two pipelines:
  v2 (default): P1 facts -> P2 Types.lean -> P5 router -> P3 hidden behaviour -> P4 unit-by-unit translation
      (+ P6 machine checks) -> session A Spec (spec_writer/v2, sample Types) -> Model 2 check -> Theorem ->
      P7 metadata row. See docs/translation-design.md.
  v1: single-shot Impl translation with the legacy shared State; kept unchanged for the baseline run.

Usage:
  python pipeline/scripts/convert.py --api <api_id> --offline          # v2 without model calls
  python pipeline/scripts/convert.py --api <api_id>                    # v2 (needs 9router + NINEROUTER_API_KEY)
  python pipeline/scripts/convert.py --api <api_id> --pipeline v1 [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_GLOBS = ("source.*",)


# ---------------------------------------------------------------- config / raw

def load_config(path: Path) -> dict:
    import yaml  # local import so --help works without deps
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def camel(api_id: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^0-9A-Za-z]+", api_id) if p)


@dataclass
class Raw:
    api_id: str
    openapi: str
    description: str
    source: str


def read_raw(raw_dir: Path, api_id: str) -> Raw:
    d = raw_dir / api_id
    if not d.is_dir():
        sys.exit(f"missing {d}")
    openapi = next((p.read_text(encoding="utf-8") for p in sorted(d.glob("openapi.*"))), "")
    desc_p = d / "description.md"
    description = desc_p.read_text(encoding="utf-8") if desc_p.exists() else ""
    # Single-file `source.*` and/or a multi-file `source/` tree (e.g. Spring apps from WFD).
    srcs = [p for g in SOURCE_GLOBS for p in sorted(d.glob(g)) if p.is_file()]
    if (d / "source").is_dir():
        srcs += sorted(p for p in (d / "source").rglob("*") if p.is_file())
    source = "\n\n".join(
        f"### {p.relative_to(d).as_posix()}\n```\n{p.read_text(encoding='utf-8')}\n```" for p in srcs)
    if not openapi or not source:
        sys.exit(f"{d} needs openapi.yaml and source.*")
    # PROVENANCE.md is deliberately never sent to a model.
    return Raw(api_id, openapi, description, source)


# ---------------------------------------------------------------- prompts

def prompt_text(prompts_dir: Path, name: str) -> tuple[str, str]:
    text = (prompts_dir / f"{name}.md").read_text(encoding="utf-8")
    m = re.search(r"prompt_version:\s*(\S+)", text)
    return text, (m.group(1) if m else name)


def raw_block(raw: Raw) -> str:
    return (f"# API id: {raw.api_id}  (Lean ApiId: {camel(raw.api_id)})\n\n"
            f"## OpenAPI\n```yaml\n{raw.openapi}\n```\n\n"
            f"## Natural-language description\n{raw.description or '(none)'}\n\n"
            f"## Raw source code\n{raw.source}\n")


def spec_messages(sys_prompt: str, raw: Raw) -> list[dict]:
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": raw_block(raw)}]


def impl_messages(sys_prompt: str, raw: Raw) -> list[dict]:
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": raw_block(raw)}]


def check_messages(sys_prompt: str, raw: Raw, spec: str) -> list[dict]:
    user = f"{raw_block(raw)}\n## Spec.lean\n```lean\n{spec}\n```\n"
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]


def assert_isolated(messages: list[dict], forbidden: dict[str, str]) -> None:
    """Fail loudly if a session's messages contain text it must not see."""
    blob = "\n".join(m["content"] for m in messages)
    for label, text in forbidden.items():
        if text and text.strip() and text.strip() in blob:
            raise AssertionError(f"isolation violated: {label} leaked into a session")


# ---------------------------------------------------------------- LLM

@dataclass
class Usage:
    prompt: int = 0
    completion: int = 0
    models: set = field(default_factory=set)

    def add(self, resp) -> None:
        if getattr(resp, "usage", None):
            self.prompt += resp.usage.prompt_tokens or 0
            self.completion += resp.usage.completion_tokens or 0
        self.models.add(getattr(resp, "model", None) or "unknown")


class LLM:
    def __init__(self, cfg: dict, log_path: Path):
        import os
        key = os.environ.get(cfg["gateway"]["api_key_env"])
        if not key:
            sys.exit(f"env var {cfg['gateway']['api_key_env']} is not set")
        self.stream = cfg["generation"].get("stream", False)
        if self.stream:
            from harness.llm_client import ChatClient
            self.client = ChatClient(cfg["gateway"]["base_url"], cfg["models"]["model1"], key,
                                     temperature=cfg["generation"]["temperature"],
                                     max_tokens=cfg["generation"]["max_tokens"],
                                     timeout=cfg["generation"].get("wall_seconds", 900), stream=True)
        else:
            from openai import OpenAI
            self.client = OpenAI(base_url=cfg["gateway"]["base_url"], api_key=key)
        self.temperature = cfg["generation"]["temperature"]
        self.max_tokens = cfg["generation"]["max_tokens"]
        self.log_path = log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def chat(self, model: str, messages: list[dict], usage: Usage, tag: str) -> str:
        if self.stream:
            if model != self.client.model:
                raise ValueError("Streaming client is pinned to model1; use the default client for model2")
            self.client.max_tokens = self.max_tokens
            text = self.client.complete(messages)
            meta = self.client.last_completion
            usage.prompt += meta.get("prompt_tokens") or 0
            usage.completion += meta.get("completion_tokens") or 0
            usage.models.add(meta.get("model_reported") or "unknown")
            answered = meta.get("model_reported")
        else:
            resp = self.client.chat.completions.create(
                model=model, messages=messages,
                temperature=self.temperature, max_tokens=self.max_tokens)
            usage.add(resp)
            text = resp.choices[0].message.content or ""
            answered = getattr(resp, "model", None)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": dt.datetime.now(dt.timezone.utc).isoformat(), "tag": tag,
                "requested_model": model, "answered_model": answered,
                "messages": messages, "response": text}, ensure_ascii=False) + "\n")
        return text


def extract_lean(text: str) -> str:
    blocks = re.findall(r"```lean\s*\n(.*?)```", text, flags=re.S)
    if not blocks:
        raise ValueError("no ```lean block in model output")
    return blocks[-1].strip() + "\n"


# ---------------------------------------------------------------- lean

def lake_build(module: str) -> tuple[bool, str]:
    p = subprocess.run(["lake", "build", module], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return p.returncode == 0, (p.stdout + p.stderr)


def theorem_text(api: str) -> str:
    return (f"import WebApiBench.{api}.Spec\nimport WebApiBench.{api}.Impl\n\n"
            f"/-- Generated by pipeline/scripts/convert.py: the implementation satisfies the spec. -/\n"
            f"theorem impl_satisfies_spec :\n"
            f"    WebApiBench.{api}.Spec.Spec WebApiBench.{api}.Impl.step := by\n  sorry\n")


# ---------------------------------------------------------------- stubs for later work

def run_trace_check(api_id: str) -> None:
    """TODO (not required this week): #eval Impl on tests/<api>/traces.json vs real responses."""


def run_mutant_check(api_id: str) -> None:
    """TODO (not required this week): spec must accept real traces and reject tests/<api>/mutants.json."""


# ---------------------------------------------------------------- main

def run_v1(args, cfg_path: Path) -> None:
    """Pipeline v1 (single-shot Impl translation, shared legacy `WebApiBench.State`). Kept unchanged for the
    baseline run of docs/translation-design.md §8."""
    cfg = load_config(cfg_path)
    paths = cfg["paths"]
    api_id, api = args.api, camel(args.api)
    raw = read_raw(ROOT / paths["raw_dir"], api_id)
    pdir = ROOT / paths["prompts_dir"]
    sp, sp_v = prompt_text(pdir, "spec_writer")
    ip, ip_v = prompt_text(pdir, "impl_translator")
    cp, cp_v = prompt_text(pdir, "spec_checker")

    if args.dry_run:
        # Placeholders stand in for generated files, to test the isolation guards.
        fake_spec, fake_impl = "-- FAKE_SPEC_MARKER_123", "-- FAKE_IMPL_MARKER_456"
        a = spec_messages(sp, raw)
        b = impl_messages(ip, raw)
        c = check_messages(cp, raw, fake_spec)
        assert_isolated(a, {"Impl": fake_impl})
        assert_isolated(b, {"Spec": fake_spec})
        assert_isolated(c, {"Impl": fake_impl})
        for name, m in (("spec(A)", a), ("impl(B)", b), ("check(M2)", c)):
            print(f"{name}: {sum(len(x['content']) for x in m)} chars")
        print("dry-run OK; isolation guards pass")
        return

    log_dir = ROOT / paths["log_dir"] / api_id
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    llm = LLM(cfg, log_dir / f"{stamp}.jsonl")
    m1, m2 = cfg["models"]["model1"], cfg["models"]["model2"]
    out_dir = ROOT / paths["lean_dir"] / api
    out_dir.mkdir(parents=True, exist_ok=True)
    u1, u2 = Usage(), Usage()

    # 1. Session A: Spec (no Impl in context)
    spec = extract_lean(llm.chat(m1, spec_messages(sp, raw), u1, "spec"))
    (out_dir / "Spec.lean").write_text(spec, encoding="utf-8")
    spec_ok, spec_log = lake_build(f"WebApiBench.{api}.Spec")

    # 2. Session B: Impl (no Spec in context), build + repair loop
    msgs = impl_messages(ip, raw)
    assert_isolated(msgs, {"Spec": spec})
    impl = extract_lean(llm.chat(m1, msgs, u1, "impl"))
    rounds, impl_ok, impl_log = 0, False, ""
    while True:
        (out_dir / "Impl.lean").write_text(impl, encoding="utf-8")
        impl_ok, impl_log = lake_build(f"WebApiBench.{api}.Impl")
        if impl_ok or rounds >= cfg["generation"]["max_repair_rounds"]:
            break
        rounds += 1
        msgs = msgs + [{"role": "assistant", "content": f"```lean\n{impl}```"},
                       {"role": "user", "content": f"lake build failed:\n```\n{impl_log[-6000:]}\n```\nReturn the full corrected Impl.lean."}]
        assert_isolated(msgs, {"Spec": spec})
        impl = extract_lean(llm.chat(m1, msgs, u1, f"impl_repair_{rounds}"))

    # 3. Model 2: spec check (spec + raw only; never Impl)
    cmsgs = check_messages(cp, raw, spec)
    assert_isolated(cmsgs, {"Impl": impl})
    report = llm.chat(m2, cmsgs, u2, "spec_check")
    (out_dir / "SpecCheck.md").write_text(report, encoding="utf-8")
    verdict = re.search(r"\b(PASS_WITH_WARNINGS|PASS|FAIL)\b", report.split("## Verdict")[-1])

    # 4. Theorem.lean (only if both compile)
    if spec_ok and impl_ok:
        (out_dir / "Theorem.lean").write_text(theorem_text(api), encoding="utf-8")
        thm_ok, _ = lake_build(f"WebApiBench.{api}.Theorem")
    else:
        thm_ok = False
    run_trace_check(api_id)
    run_mutant_check(api_id)

    # Quarantine files that do not compile so they cannot break `lake build` of the whole library.
    qdir = log_dir / f"{stamp}_failed"
    for name, ok in (("Spec", spec_ok), ("Impl", impl_ok), ("Theorem", thm_ok)):
        f = out_dir / f"{name}.lean"
        if f.exists() and not ok:
            qdir.mkdir(parents=True, exist_ok=True)
            f.replace(qdir / f.name)

    # 5. dataset row
    row = {
        "api_id": api_id, "timestamp": stamp,
        "model1_requested": m1, "model2_requested": m2,
        "model1_answered": sorted(u1.models), "model2_answered": sorted(u2.models),
        "temperature": cfg["generation"]["temperature"],
        "prompt_versions": {"spec_writer": sp_v, "impl_translator": ip_v, "spec_checker": cp_v},
        "harness": cfg.get("harness", {}),
        "repair_rounds": rounds,
        "tokens": {"model1": {"prompt": u1.prompt, "completion": u1.completion},
                   "model2": {"prompt": u2.prompt, "completion": u2.completion}},
        "build": {"spec": spec_ok, "impl": impl_ok, "theorem": thm_ok},
        "spec_check_verdict": verdict.group(1) if verdict else None,
        "review_status": "pending", "false_theorem": None,
    }
    ds = ROOT / paths["dataset"]
    ds.parent.mkdir(parents=True, exist_ok=True)
    with open(ds, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps(row, indent=2, ensure_ascii=False))


# ================================================================ pipeline v2
# P1 facts -> P2 Types.lean -> P5 router -> P3 hidden behaviour -> P4 unit translation (+P6) ->
# session A Spec -> Model 2 spec check -> Theorem -> P7 metadata row. See docs/translation-design.md.

def _scripts():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import hidden as P3, translate as P4, check as P6, metadata as P7     # noqa: E401
    return P3, P4, P6, P7


def _py(script: str, *args: str) -> None:
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve().parent / script), *args],
                   cwd=ROOT, check=True)


def spec_header(api: str) -> str:
    return ("/-\n  Spec of the sample. Header and `end` GENERATED by pipeline/scripts/convert.py (v2);\n"
            "  body written by Model 1, session A (spec_writer/v2), which never sees the implementation.\n-/\n"
            f"import WebApiBench.Common\nimport WebApiBench.{api}.Types\n\n"
            f"namespace WebApiBench.{api}.Spec\nopen WebApiBench WebApiBench.{api}\n\n")


def theorem_text_v2(api: str) -> str:
    return (f"import WebApiBench.{api}.Spec\nimport WebApiBench.{api}.Impl.Router\n\n"
            "/-- Generated by pipeline/scripts/convert.py (v2): the implementation satisfies the spec. -/\n"
            f"theorem WebApiBench.{api}.impl_satisfies_spec :\n"
            f"    WebApiBench.{api}.Spec.Spec WebApiBench.{api}.Impl.step := by\n  sorry\n")


def spec_hints(app: str | None, endpoint_paths: set[str]) -> str:
    """suggested_properties of dataset_selection/workflows.csv whose steps touch the module (session A only)."""
    import csv
    wf = ROOT / "dataset_selection" / "workflows.csv"
    if not app or not wf.exists():
        return ""
    with open(wf, encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("app") == app]
    out = []
    for r in rows:
        if any(p and p in r.get("steps", "") for p in endpoint_paths):
            out.append(f"- {r['workflow_id']} ({r['steps']}): {r['suggested_properties']}")
    return "\n".join(out)


def impl_forbidden(api: str, sample_dir: Path) -> dict[str, str]:
    """Texts sessions A and Model 2 must never see: lines of the translated implementation and of the hidden
    behaviour analysis (session B output). Long, distinctive lines only."""
    out = {}
    for p in sorted((ROOT / "WebApiBench" / api / "Impl").glob("*.lean")):
        for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines()):
            t = ln.strip()
            if len(t) >= 50 and not t.startswith(("import ", "--", "/-", "namespace ", "open ", "end ")):
                out[f"{p.name}:{i + 1}"] = t
    hp = sample_dir / "hidden.json"
    if hp.exists():
        for i, ln in enumerate(hp.read_text(encoding="utf-8").splitlines()):
            t = ln.strip()
            if len(t) >= 60:
                out[f"hidden.json:{i + 1}"] = t
    return out


def spec_messages_v2(sys_prompt: str, raw: "Raw", api: str, hints: str, common_api: str) -> list[dict]:
    types = (ROOT / "WebApiBench" / api / "Types.lean").read_text(encoding="utf-8")
    user = (raw_block(raw) + f"\n## Hints about expected properties (may be incomplete)\n{hints or '(none)'}\n\n"
            f"## Types.lean (namespace WebApiBench.{api})\n```lean\n{types}\n```\n\n"
            f"## WebApiBench.Common (shared library)\n{common_api}\n")
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]


def check_messages_v2(sys_prompt: str, raw: "Raw", api: str, spec: str) -> list[dict]:
    types = (ROOT / "WebApiBench" / api / "Types.lean").read_text(encoding="utf-8")
    user = (f"{raw_block(raw)}\n## Types.lean (data shapes used by the spec)\n```lean\n{types}\n```\n\n"
            f"## Spec.lean\n```lean\n{spec}\n```\n")
    return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]


def run_v2(args, cfg_path: Path) -> int:
    P3, P4, P6, P7 = _scripts()
    cfg = load_config(cfg_path)
    paths = cfg["paths"]
    api_id = args.api
    raw_dir = ROOT / paths["raw_dir"] / api_id
    if not raw_dir.is_dir():
        sys.exit(f"missing {raw_dir} (package it with pipeline/scripts/package.py first)")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log_dir = ROOT / paths["log_dir"] / api_id
    log_dir.mkdir(parents=True, exist_ok=True)

    # code steps: P1, P2, P5
    if args.refresh or not (raw_dir / "facts.json").exists():
        _py("facts.py", "--raw", api_id)
    if args.refresh or not (raw_dir / "types.json").exists():
        _py("gen_types.py", "--raw", api_id)
    if args.refresh or not (raw_dir / "router.json").exists():
        _py("gen_router.py", "--raw", api_id)
    api = json.loads((raw_dir / "router.json").read_text(encoding="utf-8"))["lean_api_id"]
    raw = read_raw(ROOT / paths["raw_dir"], api_id)
    facts = json.loads((raw_dir / "facts.json").read_text(encoding="utf-8"))
    sp, sp_v = prompt_text(ROOT / paths["prompts_dir"], "spec_writer_v2")
    cp, cp_v = prompt_text(ROOT / paths["prompts_dir"], "spec_checker")
    hints = spec_hints(facts.get("app"), {e.get("selection", {}).get("path") or (e.get("mapping") or {}).get("path")
                                         for e in facts["endpoints"]})
    common_api = P4.common_source()

    if args.offline:
        print(f"[offline] {api_id}: code steps done; model steps are dry-runs")
        P3.run(api_id, cfg_path, dry_run=True)
        P4.run(api_id, cfg_path, dry_run=True)
        a = spec_messages_v2(sp, raw, api, hints, common_api)
        assert_isolated(a, impl_forbidden(api, raw_dir))
        print(f"{api_id}: spec (session A) dry-run OK ({sp_v}); isolation guard passed; "
              f"{sum(len(m['content']) for m in a)} chars ≈ {P3.estimate_tokens(sum(len(m['content']) for m in a))} tokens")
        chk = P6.check(api_id)
        row = P7.build_row(api_id, cfg, raw_root=ROOT / paths["raw_dir"], offline=True)
        (log_dir / "row.preview.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{api_id}: P6 {'OK' if chk['ok'] else 'FAIL'}{' (stub handlers)' if chk['stub'] else ''}; "
              f"metadata row preview -> {(log_dir / 'row.preview.json').relative_to(ROOT)} (not written to the dataset)")
        return 0

    # P3 hidden behaviour (session B)
    hp = raw_dir / "hidden.json"
    valid_hidden = hp.exists() and json.loads(hp.read_text(encoding="utf-8")).get("provenance", {}).get("valid")
    if args.redo or not valid_hidden:
        P3.run(api_id, cfg_path, dry_run=False)
    # P4 translation (session B) + P6
    P4.run(api_id, cfg_path, dry_run=False)

    llm = LLM(cfg, log_dir / f"{stamp}_spec.jsonl")
    m1, m2 = cfg["models"]["model1"], cfg["models"]["model2"]
    u1, u2 = Usage(), Usage()
    max_rounds = cfg["generation"]["max_repair_rounds"]
    out_dir = ROOT / paths["lean_dir"] / api

    # session A: Spec (never sees Impl nor hidden.json)
    msgs = spec_messages_v2(sp, raw, api, hints, common_api)
    forb = impl_forbidden(api, raw_dir)
    assert_isolated(msgs, forb)
    rounds, spec_ok, body = 0, False, ""
    while True:
        text = llm.chat(m1, msgs, u1, "spec" if rounds == 0 else f"spec_repair_{rounds}")
        try:
            body = P4.extract_lean(text)
            (out_dir / "Spec.lean").write_text(spec_header(api) + body + f"\nend WebApiBench.{api}.Spec\n", encoding="utf-8")
            b = P6.build(f"WebApiBench.{api}.Spec")
            lex = P6.lexical([out_dir / "Spec.lean"])
            errs = [f"[{e['label']}] line {e['line'] - spec_header(api).count(chr(10))}: {e['message']}" for e in b["errors"]]
            errs += [f"[forbidden] `{h['construct']}`" for h in lex]
            if not b["ok"] and not b["errors"]:
                errs.append("build failed: " + b.get("log_tail", "")[-800:])
            spec_ok = not errs
        except ValueError as ex:
            errs = [str(ex)]
        if spec_ok or rounds >= max_rounds:
            break
        rounds += 1
        msgs = msgs + [{"role": "assistant", "content": text},
                       {"role": "user", "content": "lake build failed:\n- " + "\n- ".join(errs[:40]) +
                        "\nReturn the FULL corrected body in one ```lean block."}]
        assert_isolated(msgs, forb)
    spec_text = (out_dir / "Spec.lean").read_text(encoding="utf-8") if (out_dir / "Spec.lean").exists() else ""

    # Model 2: spec check (spec + raw + Types; never Impl)
    cmsgs = check_messages_v2(cp, raw, api, spec_text)
    assert_isolated(cmsgs, forb)
    report = llm.chat(m2, cmsgs, u2, "spec_check")
    (raw_dir / "spec_check.md").write_text(report, encoding="utf-8")
    verdict = re.search(r"\b(PASS_WITH_WARNINGS|PASS|FAIL)\b", report.split("## Verdict")[-1])

    # Theorem
    thm_ok = False
    impl_ok = P6.build(f"WebApiBench.{api}.Impl.Router")["ok"]
    if spec_ok and impl_ok:
        (out_dir / "Theorem.lean").write_text(theorem_text_v2(api), encoding="utf-8")
        thm_ok = P6.build(f"WebApiBench.{api}.Theorem")["ok"]
    qdir = log_dir / f"{stamp}_failed"
    for name, ok in (("Spec", spec_ok), ("Theorem", thm_ok)):
        f = out_dir / f"{name}.lean"
        if f.exists() and not ok:
            qdir.mkdir(parents=True, exist_ok=True)
            f.replace(qdir / f.name)
    if not spec_ok:
        # the theorem imports the spec; without a spec no theorem can stay in the library
        (out_dir / "Theorem.lean").unlink(missing_ok=True)

    spec_rec = {"build": spec_ok, "repair_rounds": rounds, "tokens": {"prompt": u1.prompt, "completion": u1.completion},
                "check_tokens": {"prompt": u2.prompt, "completion": u2.completion},
                "model1_answered": sorted(u1.models), "model2_answered": sorted(u2.models),
                "verdict": verdict.group(1) if verdict else None, "theorem_build": thm_ok,
                "spec_prompt_version": sp_v, "check_prompt_version": cp_v}
    row = P7.build_row(api_id, cfg, spec=spec_rec, raw_root=ROOT / paths["raw_dir"])
    P7.append_row(row, ROOT / paths["dataset"])
    print(json.dumps({k: row[k] for k in ("api_id", "machine_status", "spec_check_verdict", "theorem_build")},
                     ensure_ascii=False))
    return 0 if row["machine_status"] == "complete" else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", required=True)
    ap.add_argument("--config", default=str(ROOT / "pipeline" / "config.yaml"))
    ap.add_argument("--pipeline", choices=("v1", "v2"), default="v2", help="v1 = single-shot baseline")
    ap.add_argument("--dry-run", action="store_true", help="v1: build prompts and check isolation; v2: same as --offline")
    ap.add_argument("--offline", action="store_true", help="v2: run the code steps, dry-run the model steps, preview the row")
    ap.add_argument("--refresh", action="store_true", help="v2: re-run P1/P2/P5 even if their outputs exist")
    ap.add_argument("--redo", action="store_true", help="v2: re-run P3 even if a valid hidden.json exists")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        cfg_path = ROOT / "pipeline" / "config.example.yaml"
    if args.pipeline == "v1":
        run_v1(args, cfg_path)
        return
    args.offline = args.offline or args.dry_run
    sys.exit(run_v2(args, cfg_path))


if __name__ == "__main__":
    main()
