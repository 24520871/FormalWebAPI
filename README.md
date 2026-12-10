# FormalWebAPI — Web API → Lean benchmarks

Research repository for benchmarks on LLM modeling and verification of Web APIs in Lean 4.
Benchmarks are organized by API under `benchmarks/<api_id>/` and share **Lean 4.15.0**,
one Lake workspace, and a dependency lockfile at the repository root. See
[BASELINE.md](BASELINE.md) for shared environment rules and how to add an API.

## Agent harness interface

[SRCFA](docs/srcfa/README.md) adds the incremental Python → Lean formalization
workflow from [the implementation plan](docs/SRCFA_IMPLEMENTATION_PLAN.md).
It shares the existing sandbox infrastructure and Lean 4.15.0 pin. Start with
`make srcfa-test`, `make srcfa-validate` and `make srcfa-ingest`; these require
no model. `make srcfa-doctor` runs a real compiler probe in disposable offline
sandboxes. The M0–M4 path includes isolated Python/Lean execution, semantic
counterexamples, bounded LLM repair, guarded resume and frozen empirical results.
Install `harness/requirements-srcfa.txt`.
The default model is NVIDIA `mistralai/mistral-large-4-1t-a52b`, configured in
`configs/srcfa/nvidia.yaml`; `make srcfa-model-smoke` checks it using the host's
`NVIDIA_API_KEY`. The earlier OpenRouter preset remains available through
`SRCFA_CONFIG=configs/srcfa/openrouter.yaml`. Run `make srcfa-run` for translation/repair and
`make srcfa-integration-test` for real isolated execution tests. Proof checking
remains a separate later phase.

**SRCFA now defaults to the 14 source-executed VAmPI endpoints**, in vulnerable
and secure modes. Run `make srcfa-vampi-setup` once to fetch hash-pinned Python
dependencies, export `NVIDIA_API_KEY`, then run `make srcfa-run`. Select one with
`make srcfa-run SRCFA_ENDPOINT=book_get_details`. The TUI tracks model/worker
activity. Per-endpoint and aggregate JSON/CSV scores cover the ten evaluation
criteria, retaining unknown proof status. See the
[VAmPI SRCFA guide](docs/srcfa/vampi.md) and
[evaluation skill](skills/srcfa-lean-evaluation/SKILL.md).
This path compares original Python handler execution and DB state with generated
Lean; it does not read a reference Lean solution. The legacy T1–T5 seed workflow
is separate (`make vampi-seed-run`) and still requires its declared public Lean
context files, which may be absent from this checkout.

[harness/README.md](harness/README.md) documents the initial DeepSeek Harness SDK
runner, endpoint configuration for 9router/self-hosted/Modal, task export,
independent trajectories, deadlines, and execution logs. It is separate from the
older dataset-generation pipeline. A completed agent trajectory is not yet an
independently evaluated benchmark solution.

For SDK-backed ReAct across T1–T5, run `python -m harness verify --all-tasks
--config harness/config.yaml` on the host. The host calls
the LLM; file tools, shell commands and Lean evaluation run in two fresh,
separate offline sandboxes that are destroyed after each attempt.
See the SDK ReAct section of [harness/README.md](harness/README.md).

[sandbox/README.MD](sandbox/README.MD) documents the pinned sandbox image,
read-only inputs/toolchain, CPU/memory/PID/disk limits and cleanup lifecycle.
The `verify` controller manages these sandboxes automatically.

## Self-verifiable benchmarks

| Benchmark | Lean | Contents | Guide |
|---|---|---|---|
| [VAmPI](benchmarks/vampi/README.md) | 4.15.0 | 14 operations, tasks T1–T5, vulnerable V1, deliberately patched V2; 43 handler cases + 20 parser cases comparing Python and Lean | [VERIFICATION.md](benchmarks/vampi/VERIFICATION.md) |

```bash
# In the integrated version on branch benchmark/vampi-lean4:
git switch benchmark/vampi-lean4
# Run from the FormalWebAPI root:
lake build
lake env lean benchmarks/vampi/tools/audit_vampi.lean
```

To independently verify the API → Lean translation, start with the
[Verification Guide](benchmarks/vampi/VERIFICATION.md): install the environment,
inspect the source, build/audit, compare behavior, and collect review evidence.
These steps require no API key and make no LLM calls.

## Shared baseline layout

```text
lean-toolchain           shared Lean 4.15.0
lakefile.lean            registers all benchmark libraries as default targets
lake-manifest.json       shared Lean dependencies (currently core/Std only)
benchmarks/<api_id>/     per-API source, metadata, proofs, tools, and reports
benchmarks/vampi/        VampiFormal library and VAmPI data
WebApiBench/             existing library/pipeline
pipeline/, raw/, ...     dataset-generation pipeline and existing data
```

Run `lake build` **at the repository root** to build both `WebApiBench` and
`VampiFormal`. Library and namespace names may differ, but the Lean compiler and
dependencies are shared. Child benchmarks have no separate `lean-toolchain`, Lake
configuration, or lockfile. Source API dependencies (Flask, Spring, etc.) are
pinned separately to preserve the original source.

## Existing WebApiBench pipeline

Benchmark for LLM formal verification of Web APIs (with SkillNet as an experimental condition).
Phase 1 (this repo today): turn raw Web API code into Lean 4 `Spec` + `Impl` + `Theorem` (with `sorry`) using two
DeepSeek models through a local 9router gateway. Phase 2: self-hosted models prove the theorems.

### Layout
```
raw/<sample>/        source/, openapi.json, LICENSE, PROVENANCE.md, manifest.json (P0); facts.json (P1),
                     types.json (P2), router.json (P5), hidden.json (P3), translation.json (P4)
WebApiBench/Common/  shared JVal / Request / Response / Status / Route / Table / Auth / Oracle (+ Tests)
WebApiBench/<ApiId>/ Types.lean (P2), Impl/Router.lean (P5), Impl/U*_*.lean + Impl/Handlers.lean (P4),
                     Spec.lean (session A), Theorem.lean (`sorry`)
tests/<api_id>/      traces.json, mutants.json            (later)
pipeline/            prompts/, scripts/ (package, facts, gen_types, gen_router, hidden, translate, check,
                     metadata, convert), tests/, config.example.yaml
metadata/dataset.jsonl   one row per generated sample (P7)
eval/                phase-2 harness (later)
```
Design and status of every step: [docs/translation-design.md](docs/translation-design.md).
Dataset files are generated by `convert.py`; do not edit `Spec.lean` / `Impl.lean` by hand.

### Run
```powershell
pip install -r pipeline/requirements.txt
copy pipeline\config.example.yaml pipeline\config.yaml
$env:NINEROUTER_API_KEY = Read-Host -MaskInput "9router API key"   # never commit
lake build                                                           # needs Lean via elan
# P0 (once per sample, needs a WFD/EMB checkout)
python pipeline/scripts/package.py --module blogapi:AlbumController --emb <EMB>
# pipeline v2 without model calls: code steps + dry-runs + metadata row preview
python pipeline/scripts/convert.py --api blogapi-AlbumController --offline
# pipeline v2 with the models (P3, P4, Spec, Model 2) -> row in metadata/dataset.jsonl
python pipeline/scripts/convert.py --api blogapi-AlbumController
# v1 baseline (single-shot translation)
python pipeline/scripts/convert.py --api <api_id> --pipeline v1 [--dry-run]
# tests of the pipeline (no model calls)
python -m unittest discover -s pipeline/tests -v
```
