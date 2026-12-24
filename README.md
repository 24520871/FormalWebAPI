# FormalWebAPI — Web API → Lean benchmarks

Research repository for benchmarks on LLM modeling and verification of Web APIs in Lean 4.
Benchmarks are organized by API under `benchmarks/<api_id>/` and share **Lean 4.15.0**,
one Lake workspace, and a dependency lockfile at the repository root. See
[BASELINE.md](docs/BASELINE.md) for shared environment rules and how to add an API.

## Agent harness interface

[harness/README.md](harness/README.md) documents the initial DeepSeek Harness SDK
runner, endpoint configuration for 9router/self-hosted/Modal, task export,
independent trajectories, deadlines, and execution logs. The T1 translation loop lives here. A completed agent trajectory is not yet an
independently evaluated benchmark solution.

[sandbox/README.md](sandbox/README.md) provides the reproducible Docker + gVisor
setup, locked toolchain image, offline smoke tests, and isolated command executor
for exported public benchmark inputs. The agent harness does not yet select this
executor automatically.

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
benchmarks/wfd/          WFD (WebFuzzing/Dataset) data and the WebApiBench library
harness/                 T1 translation, verify loop, and agent runner
docs/, sandbox/, skills/ documentation, isolated execution, agent skill
```

Run `lake build` **at the repository root** to build both `WebApiBench` and
`VampiFormal`. Library and namespace names may differ, but the Lean compiler and
dependencies are shared. Child benchmarks have no separate `lean-toolchain`, Lake
configuration, or lockfile. Source API dependencies (Flask, Spring, etc.) are
pinned separately to preserve the original source.

## WFD data

<<<<<<< HEAD
For the independent [Java → Lean transpiler](pipeline/transpiler/README.md), run
`python3 pipeline/scripts/transpile.py --raw http-patch-spring`. It generates a partial
candidate and runs P6 in a separate workspace under `pipeline/out/transpiler/`.

Benchmark for LLM formal verification of Web APIs (with SkillNet as an experimental condition).
Phase 1 (this repo today): turn raw Web API code into Lean 4 `Spec` + `Impl` + `Theorem` (with `sorry`) using two
DeepSeek models through a local 9router gateway. Phase 2: self-hosted models prove the theorems.
=======
Everything from WFD (WebFuzzing/Dataset) is under `benchmarks/wfd/`:
>>>>>>> origin/main

| Folder | Contents |
|---|---|
| `selection/` | selected endpoints, apps, workflows; `archive_full/` keeps the rejected ones |
| `raw_slices/` | source slices of the 16 selected apps |
| `samples/<sample>/` | packaged samples: source, `openapi.json`, `PROVENANCE.md`, `facts.json` |
| `scripts/` | selection (`tier*.py`) and packaging (`package.py`, `facts.py`) |
| `lean/` | `WebApiBench`, the shared Lean library (request, response, tables, auth, routing) |

No model is called:

```powershell
# package one controller (needs a WFD/EMB checkout)
python benchmarks/wfd/scripts/package.py --module blogapi:AlbumController --emb <EMB>
# recompute the facts of a packaged sample
python benchmarks/wfd/scripts/facts.py --raw blogapi-AlbumController
```
