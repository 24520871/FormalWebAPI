# SRCFA implementation evidence

M0–M4 are implemented for the closed scalar pure-function subset. The latest
M2–M4 evidence is recorded below, dated 2026-12-10. The earlier M0–M1 checkpoint
and its measured numbers are retained as history; its pending-work descriptions
apply to that checkpoint. Formal checking (M5) remains NOT_RUN.

## M0: repository discovery and real compiler probe

Existing shared toolchain: `leanprover/lean4:v4.15.0`; Lake dependencies are
core-only. Existing image pin from `sandbox/runtime-lock.json`:
`sha256:62fad8eb54954345f0ba2b3e5910efb8d520bb736453f4908b7810b471575db9`.
No root Lean configuration or existing sandbox image was replaced.

Actual command:

```bash
.venv/bin/python -m harness srcfa doctor --config configs/srcfa/dev.yaml --probe-sandbox
```

Exit 0, status `READY_FOR_M2`. Actual worker compiler reported:
`Lean (version 4.15.0, x86_64-unknown-linux-gnu, commit 11651562caae, Release)`.
The probe compiled a trusted `Int → Int → Bool → Bool` function, kernel-checked
the example `canAccess u o true = true` by `rfl`, executed the function and
returned exactly `true\n` with exit 0 and empty stderr. Both owned sandboxes
were removed; lifecycle records report `cleanup_complete=true`.

Saved evidence under the existing ignored outputs tree:

- `results/raw_outputs/srcfa/run-91a834836dcb450e847390363dc7b8ba/doctor.json`
- `results/raw_outputs/srcfa/run-91a834836dcb450e847390363dc7b8ba/sandbox-lifecycle.json`

This validates the actual probe and existing isolation setup only. The source
reference worker, candidate interface/runner, admissibility/environment audit
and adversarial SRCFA execution matrix remain M2. No root `lake build` or
full VAmPI verification was claimed by this probe.

## M1: contracts, ingestion, storage, budgets, CLI

Implemented strict frozen/versioned protocol aggregates; explicit domains;
canonical typed scalar/container codecs; separate execution/error outcomes;
implementation/proof proposals; candidate provenance and initial report/count
contracts. Schemas reject unknown fields, type coercion, duplicate fixture IDs,
path traversal, oversized frames, duplicate JSON/YAML keys and YAML aliases.
Scalar fixtures are checked without importing or executing source.

Storage publishes create-only files, preserves exact snapshots and digests,
rejects symlink/special-file access, binds candidate identities to their trusted
context, preserves repair lineage/diffs and checks tampering. Audit events are
append-only and hash-chained. Budgets reserve initial/repair calls, token caps
and wall time atomically, including concurrent requests, without refunds for
invalid responses. Real token accounting and provider timeout enforcement will
be connected to the translation state machine in M4.

Commands actually run:

| Command | Exit | Observed result |
|---|---:|---|
| `make srcfa-test` | 0 | 38 tests passed, none skipped |
| `make srcfa-validate` | 0 | `VALIDATED_STATIC`, 4 public cases, reference stability `NOT_RUN`, assurance `NONE` |
| `make srcfa-ingest` | 0 | `INGESTED`, private snapshot and toolchain/config identity persisted |
| `.venv/bin/python -m unittest discover -s harness/tests -v` | 0 | 109 tests discovered, 88 passed, 21 skipped |
| `.venv/bin/python -m unittest discover -s pipeline/tests -v` | 0 | 27 tests discovered, 24 passed, 3 skipped |
| `git diff --check` | 0 | No whitespace errors |

Harness skips are opt-in SDK/sandbox integration checks and host-Lean-dependent
tests. Pipeline skips require host Lake. The first harness test attempt in the
restricted command environment exited 1 because three local HTTP tests could
not open loopback sockets. The same suite run with loopback access exited 0;
no test logic was relaxed. Sandbox discovery likewise needed access to the host
D-Bus/Docker environment. These are execution-environment constraints, not
substituted or simulated evidence.

Static fixture identities:

```text
task    sha256:de72465d2756599b311e7561aefe539ccc4358c8183a5e9cfe67881af3bbf2a5
source  sha256:ad2a1fa65a334fbc031b3e2c72e4eae7a968b5fba377c5501a5412d1d7fc0f98
fixture sha256:e7497169a7b1445bc5387952512ec85bbc857059eca0b76279a87e0b46fa604e
```

The actual ingest example is saved at
`results/raw_outputs/srcfa/run-ecba50c96fbb4cd0b07a2b56da950b9f/`.

Changed/added files for this checkpoint:

- Integration: `README.md`, `Makefile`, `.github/workflows/ci.yml`,
  the SRCFA dispatch in `harness/__main__.py`.
- Dependencies/config: `harness/requirements-srcfa.txt`,
  `harness/config.openrouter.example.yaml`, `configs/srcfa/{dev,openrouter}.yaml`.
- Foundation: `srcfa/{__init__,__main__,cli,config,schemas,serialization,tasks,budget,doctor}.py`.
- Artifacts: `srcfa/storage/{__init__,artifacts,audit}.py`.
- Connection check: `srcfa/agents/{__init__,provider}.py`, `srcfa/model_smoke.py`.
- Unit tests: `srcfa/tests/{__init__,test_contracts,test_budget,test_storage,test_cli,test_provider}.py`.
- Public fixture: `benchmarks/pure/access/{source.py,task.yaml,fixtures.jsonl}`.
- Documentation: `docs/srcfa/{README,architecture,semantics,milestones}.md`.

The checkout already contained substantial harness/sandbox edits at discovery.
Those changes were preserved; the list above identifies this checkpoint's
additions rather than attributing the full worktree diff to SRCFA.

## Supplied OpenRouter model: real connection evidence

Actual command:

```bash
.venv/bin/python -m harness srcfa model-smoke --config configs/srcfa/openrouter.yaml
```

The initial restricted-network attempt exited 3 (`NETWORK_ERROR`). Re-running
with authorized network access exited 0, status `PASS`, after 10.180 seconds.
No automatic retries, model switching or fallback were used. Observed:

| Field | Actual value |
|---|---|
| Requested/reported model | `nvidia/nemotron-3-ultra-550b-a55b:free` |
| Reported provider | `Nvidia` |
| Request reasoning | `enabled=true` |
| Final content/finish reason | `READY` / `stop` |
| Actual input/output/reasoning tokens | 26 / 22 / 18 |
| Model calls charged | 1 |
| Reserved input/output token caps | 1102 / 4096 |
| Model revision provenance | `UNPINNED_PROVIDER_ALIAS` |
| Assurance | `NONE` |

The exact completion/usage receipt is saved at
`results/raw_outputs/srcfa/run-e7e806fe048543979e94fd6143019c90/model-smoke.json`.
The API key was read from the existing host environment and never written to
versioned config or the artifact. Reasoning text was excluded from the saved
completion. This is connectivity evidence only. The supplied alias does not
establish immutable model weights; scored experiments require a reviewed model
provenance policy and must disclose any provider revision limitations.

## Remaining milestones at the M1 checkpoint (historical)

M2 must implement the actual reference/candidate worker protocols, trusted
runner/interface, fail-closed Lean policy and implementation dependency audit.
It must reject incorrect type, failed build, forged stdout, timeout and escape
attempts using real workers before semantic acceptance is exposed.

M3 adds source analysis/obligations, original-source branch measurement,
differential comparison, case generation, shrinking, oracle stability/cache,
regression corpus and the complete acceptance/evidence schema. M4 wires the
reserved provider calls to translation/repair, common-corpus ranking,
checkpoint/replay, freeze and real-worker E2E tests. The M1 report schema
intentionally cannot claim translation acceptance or successful proof.

M5–M10 remain as ordered in the plan. No hidden corpus, held-out evaluation,
SkillNet promotion, source-linked proof, SMT result or VAmPI endpoint validation
is claimed by this checkpoint. No production fake LLM, compiler or sandbox
fallback exists.

## M2–M4: real execution, semantic verification and repair

Recorded 2026-12-10. The supported task interface is Int/Bool/String; container
codecs do not imply executable container-language support. The source analyzer
rejects constructs outside its explicit AST allowlist, and candidate expressions
are parsed and emitted through a closed trusted grammar. The compiler actually
parses, elaborates and checks the interface and dependency closure in a fresh
isolated workspace. Python 3.13.5 and Lean 4.15.0 execute each input in fresh
processes. This implements the scalar M2–M4 scope, without a general Python
compiler, arbitrary Lean snippets or proofs about source equivalence.

| Gate | Actual observed evidence |
|---|---|
| M2 correct/incorrect expression | Wrong AND compiles but matches 2/4 access fixtures; correct OR matches 4/4 |
| M2 rejection | Real wrong-type/compiler diagnostics, forged protocol output, timeout, network and filesystem isolation tests pass |
| M3 threshold boundary | Wrong expression matches 11/12; correct 12/12, original Python arcs 2/2 |
| M3 signed/large integers | Nat-like clamp matches 8/12 with four confirmed counterexamples; signed implementation matches 12/12 |
| M3 string codec | Empty strings, Unicode/control characters round-trip through both runtimes |
| M3 shrinking | Real mismatch preserved under replay in both runtimes within the 16-execution cap; original and minimized provenance retained |
| M3 source errors | Sticky invalid-reference receipts prevent failures/nondeterminism becoming successful cache hits after recheck, case renaming or resume |
| M4 repair and selection | Labeled fake LLM with real workers: wrong AND, rejected regressing challenger, correct OR; final 20/20 (16 fixed + 4 adaptive), frozen code and confirmed witness replay |
| M4 continuation | Interrupted request stays charged; guarded resume revalidates workers/corpus and accepts, while changed config is rejected |
| M4 real model | OpenRouter translation below reaches ACCEPTED_EMPIRICAL on 64/64 |

The completed durable validation batch is saved at
`results/raw_outputs/srcfa/validation-33729f16ee1a4010a236a7b85c6d6310/`:
`state.json` reports PASS, with four remaining semantic/loop tests in 753.042s,
two shared sandbox/auditor regressions in 86.153s, reference CLI in 25.173s,
and the actual OpenRouter translation. `shrink-state.json` separately reports
PASS for the real shrinking test in 66.629s. The other M2 and threshold tests
had already passed; no synthetic compiler or execution result substitutes for
these measurements. All nine opt-in SRCFA integration methods were exercised.

The shared sandbox now reports output truncation explicitly and remounts its
synthetic root, /dev and /proc read-only, leaving only bounded /work and /tmp
writable. The trusted auditor records new/unsafe declarations and permits only
the expected compiler-generated artifacts beneath the fixed target. Existing
sandbox abuse and exact-statement/sorry rejection tests pass after these changes.

The reference CLI receipt is
`results/raw_outputs/srcfa/run-7d1bbd53ccac4ef59f2798cf41cadb63/`: four public
fixtures replayed twice, eight actual original-source executions, with results
true/true/true/false. Its claim is VALIDATED_REFERENCE_FIXTURES only.

### Measured OpenRouter translation

`results/raw_outputs/srcfa/run-f131cbeeca2d40519d531347756ef9ef/` contains the
actual reserved call, generated proposal, compiler/audit/execution receipts,
common corpus, reports, final metrics and frozen implementation. Observed:

| Field | Measured value |
|---|---|
| Requested/reported model | nvidia/nemotron-3-ultra-550b-a55b:free |
| Translation | ACCEPTED_EMPIRICAL, 64/64 (32 fixed + 32 adaptive) |
| Required obligations | 6 SATISFIED_ON_TESTS |
| Mismatches/unresolved | 0 / 0 |
| Model calls / repair rounds | 1 / 0 |
| Input/output/reasoning tokens | 610 / 520 / 427 |
| Normalized expression | arg2 \|\| arg0 == arg1 |
| Candidate ID | sha256:f1f98adff246d5f752b680f3f87a984e0ca220caa900c74a9f218a94c708fd1b |
| Provider request / total run | 136.2s / about 625.48s |
| Formal/symbolic | NOT_RUN / NOT_RUN |

Owned sandboxes were cleaned before final publication. The provider timeout is
an I/O timeout; the overall deadline is independently checked. This run predates
the later Unicode JSONL separator fix, full-tree Python AST rejection and NVIDIA
adapter. Its exact verifier digest intentionally differs from the current tree;
historical replay requires its original verifier snapshot.

### Current implementation and checks

At the NVIDIA adapter checkpoint the suite discovers 77 tests: 68 pass and nine opt-in integration
methods skip by default. It includes mocked NVIDIA protocol tests, strict codec
and schema tests, budgets, storage, policies, reference-cache stability, common
corpus selection, loop exits and report integrity. Additional Unicode fixtures
cover U+0085/U+2028/U+2029, which must remain valid JSON string content rather
than be treated as JSONL frame boundaries.

Principal additions are srcfa/executors, srcfa/analyzer, srcfa/testing,
srcfa/verifier, translator/provider/orchestrator/replay/validation, immutable run
storage, scalar benchmark fixtures, Make/CI integration and these docs. The old
unused M1 report skeleton was removed in favor of the complete translation
report. Pre-existing unrelated harness/sandbox worktree changes were retained.

M5–M10, held-out evaluation, VAmPI route/state adapters, symbolic equivalence and
SRCFA skill retrieval/promotion remain outside this checkpoint. Coverage and
SATISFIED_ON_TESTS are empirical evidence, never a proof of equivalence. Provider
aliases remain UNPINNED_PROVIDER_ALIAS. Missing usage or incomplete execution
cannot grant acceptance; failure exits preserve the best candidate without
promoting it.

### NVIDIA default and live connectivity

The default Make preset now selects mistralai/mistral-large-4-1t-a52b directly
through NVIDIA. Streaming, high reasoning effort, temperature 0.5, top_p 1,
zero frequency/presence penalties and 8192 output tokens match the supplied
settings. The old OpenRouter preset remains explicitly selectable. There is
no automatic fallback between providers.

The initial NVIDIA stream returned READY without usage and was recorded as
USAGE_UNKNOWN. Adding stream_options.include_usage=true produced a real PASS
in 5.571s: requested/reported model matched, content READY, finish stop, actual
input/output/reasoning tokens 25/19/16, one charged call. The host-only receipt is
`results/raw_outputs/srcfa/run-207f5d6672524cd49a9ea7e352fef857/model-smoke.json`.
This verifies connectivity only, with assurance NONE. No reasoning text or API
key is persisted in the receipt.

The final Unicode-separator regression passed on actual Python/Lean workers:
one integration test in 71.158s. Unit discovery after the NVIDIA adapter passed
68 tests with nine opt-in integration skips (77 total). git diff --check passed.
The subsequent live NVIDIA translation was interrupted at the user's request;
the user will run scoring themselves. No NVIDIA translation score or accepted
translation is claimed here. Run make srcfa-run with NVIDIA_API_KEY exported
to perform it independently.

### Live terminal progress

make srcfa-run now enables --tui auto. SRCFA reuses the shared terminal/event
tail and redacted progress writer, with a dedicated dashboard for translation.
Host events report HTTP connection, validated SSE activity (chunk/byte and
reasoning/answer character counts), actual usage, pipeline stages, worker RPC
activity, corpus case results, selection and final status. There is no generated
reasoning or answer text in this feed. progress.jsonl is presentation telemetry,
separate from the verification audit. Non-TTY runs emit stderr progress and
10-second waiting heartbeats; --tui off preserves JSON-only output.

Verification uses no live model or scoring run: 75 SRCFA unit tests pass, nine
real integration methods skip by default, and all ten shared TUI tests pass.
A real pseudo-terminal smoke check rendered the live waiting state and restored
the alternate screen on exit. Tests also cover incremental stream events before
completion, unknown usage, final JSON separation, interruption/context cleanup,
terminal resizing/control characters and q requesting SIGINT on the main thread.
