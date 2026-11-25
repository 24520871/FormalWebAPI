#!/usr/bin/env python3
"""Phase-1 pipeline: raw/<api_id>/ -> Spec.lean, Impl.lean, check report, Theorem.lean, dataset.jsonl row.

Calls the 9router gateway directly (OpenAI-compatible); no agent harness.
Anti-bias rules (CLAUDE.md section 3) are enforced structurally:
  * session A (spec) and session B (impl) are independent API calls with separate message lists;
  * message builders take only what that session may see, and `assert_isolated` checks for leaks;
  * model 2 never receives Impl.lean.
Claude Code only wrote this script: Spec/Impl content comes from the models.

Usage:
  python pipeline/scripts/convert.py --api <api_id> [--config pipeline/config.yaml] [--dry-run]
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
        from openai import OpenAI
        key = os.environ.get(cfg["gateway"]["api_key_env"])
        if not key:
            sys.exit(f"env var {cfg['gateway']['api_key_env']} is not set")
        self.client = OpenAI(base_url=cfg["gateway"]["base_url"], api_key=key)
        self.temperature = cfg["generation"]["temperature"]
        self.max_tokens = cfg["generation"]["max_tokens"]
        self.log_path = log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def chat(self, model: str, messages: list[dict], usage: Usage, tag: str) -> str:
        resp = self.client.chat.completions.create(
            model=model, messages=messages,
            temperature=self.temperature, max_tokens=self.max_tokens)
        usage.add(resp)
        text = resp.choices[0].message.content or ""
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": dt.datetime.now(dt.timezone.utc).isoformat(), "tag": tag,
                "requested_model": model, "answered_model": getattr(resp, "model", None),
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

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--config", default=str(ROOT / "pipeline" / "config.yaml"))
    ap.add_argument("--dry-run", action="store_true", help="build prompts and check isolation; no API calls")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        cfg_path = ROOT / "pipeline" / "config.example.yaml"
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


if __name__ == "__main__":
    main()
