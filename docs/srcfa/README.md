# SRCFA in FormalWebAPI

SRCFA implements the M0–M4 pure-function path from the
[implementation plan](../SRCFA_IMPLEMENTATION_PLAN.md): immutable ingestion,
isolated Python/Lean execution, differential checking, counterexample repair,
non-regressing selection and frozen empirical results. It reuses the existing
sandbox lifecycle and root Lean 4.15.0 baseline.

The supported language is deliberately small; see [semantics](semantics.md).
The source-executed VAmPI endpoint adapter is now the default Make run; see the
[VAmPI guide](vampi.md) for its ten criteria, runtime and abstraction limits.
Proof checking (M5), SkillNet learning, symbolic checking and
held-out research evaluation remain later milestones. ACCEPTED_EMPIRICAL means
the complete configured development/adaptive suite and required obligations
passed. Formal status remains NOT_RUN.

## Setup and commands

    .venv/bin/python -m pip install -r harness/requirements-srcfa.txt
    make srcfa-test
    make srcfa-doctor
    make srcfa-validate
    make srcfa-reference

Doctor creates two disposable offline sandboxes from the image pinned in
sandbox/runtime-lock.json, checks their configuration, compiles/runs a trusted
Lean probe and destroys both. A successful actual probe reports
READY_FOR_TRANSLATION. Without --probe-sandbox, isolation is NOT_RUN and readiness
is NOT_READY. No image is pulled.

Static validation checks schemas, files, fixture IDs and domains without source
execution. The reference command runs each public fixture twice inside the
original Python worker. VALIDATED_REFERENCE_FIXTURES and PASS_ON_FIXTURES cover
only the tested inputs, without establishing global totality or determinism.
Neither operation calls a model.

## NVIDIA translation and repair

    # NVIDIA_API_KEY must already be exported on the host.
    make srcfa-model-smoke
    make srcfa-run
    make srcfa-run SRCFA_CONFIG=configs/srcfa/nvidia.yaml SRCFA_TASK=benchmarks/pure/threshold/task.yaml

make srcfa-run enables a live terminal dashboard automatically. It shows the
current pipeline stage and elapsed time, model call/repair counters, HTTP/SSE
activity, received chunk/byte and reasoning/answer character counts, reported
API token usage, sandbox states and per-corpus case progress. Reasoning text and
answer content are not displayed or stored in the progress feed. Stream counters
measure received data; they are not estimated token counts. While waiting, the
dashboard shows time since the last real event rather than simulated progress.

On a non-interactive terminal the same option writes progress lines and a
10-second waiting heartbeat to stderr. The final JSON remains on stdout.
q or Ctrl-C interrupts the controller and allows normal sandbox cleanup.

    make srcfa-run SRCFA_TUI=off
    .venv/bin/python -m srcfa run --task benchmarks/pure/access/task.yaml --config configs/srcfa/nvidia.yaml --tui auto

The standalone CLI defaults to --tui off for JSON consumers. Presentation
events are retained in each run's progress.jsonl, including when the UI is off.
The progress feed is separate from the hash-chained verification audit.

The scalar preset configs/srcfa/nvidia.yaml uses the existing harness
endpoint schema at harness/config.nvidia.example.yaml. It selects
mistralai/mistral-large-4-1t-a52b at https://integrate.api.nvidia.com/v1,
with streaming, reasoning_effort=high, temperature=0.5, top_p=1 and zero
frequency/presence penalties. Each call permits 8192 output tokens; the loop
reserves at most 49152 output tokens over six calls. Input reservations total
98304 tokens and the complete run has a 1800-second deadline. These differ from
the old OpenRouter output caps and do not constitute a matched-budget model
comparison. The local 32768 context cap is a conservative configuration limit.

Requests use text messages for code translation. The SSE adapter assembles final
content separately from reasoning, requires a stop and framed DONE marker,
checks the reported model, and bounds the response to 1 MiB. It requests
stream_options.include_usage=true; missing usage remains USAGE_UNKNOWN and
cannot grant translation acceptance. Provider failures consume a reserved call
and stop the run. No automatic retry or model fallback occurs. Credentials stay
in the host environment; saved completions exclude reasoning text and reject
credential echoes, including JSON-escaped echoes.

See NVIDIA's [model API reference](https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b/apireference)
for its endpoint and reasoning/streaming parameters. The old OpenRouter preset
selects nvidia/nemotron-3-ultra-550b-a55b:free with reasoning enabled and provider
fallbacks disabled. Select it explicitly with:

    make srcfa-model-smoke SRCFA_CONFIG=configs/srcfa/openrouter.yaml
    make srcfa-run SRCFA_CONFIG=configs/srcfa/openrouter.yaml

The supplied model ID does not pin immutable weights. Development explicitly
allows an unpinned model and records UNPINNED_PROVIDER_ALIAS. Research runs must
disclose this limitation or supply reviewed revision provenance.
The configs/srcfa/dev.yaml preset keeps the model disabled. The standalone run
command uses that development preset unless --config is supplied; Make selects
the VAmPI NVIDIA dataset preset by default. The model-smoke command defaults to NVIDIA.
OpenRouter settings follow its documented
[reasoning configuration](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
and [provider controls](https://openrouter.ai/docs/guides/routing/provider-selection).

Both entrypoints execute the same implementation:

    .venv/bin/python -m srcfa run --task benchmarks/pure/access/task.yaml --config configs/srcfa/nvidia.yaml
    .venv/bin/python -m harness srcfa run --task benchmarks/pure/access/task.yaml --config configs/srcfa/nvidia.yaml
    .venv/bin/python -m harness srcfa validate-task --reference --task benchmarks/pure/access/task.yaml

The model supplies one versioned JSON implementation proposal. Its lean_body
field is an expression over fixed arg0, arg1, … parameters. The trusted wrapper
fixes imports, namespace, declaration name/type, interface and serialization.
The host parses the expression into a closed AST and emits Lean from that AST.
Candidate declarations, imports, macros, tactics, IO and shell operations are
outside this grammar.

Each candidate builds in a fresh workspace. The actual Lean frontend audits its
safe dependency closure; the trusted runner checks its fixed interface. The
verifier executes original Python and Lean on identical typed inputs. Only
replay-stable reference outcomes enter the cache, keyed by complete immutable
source/contract/fixture/codec/runner/image context. Mismatches are replayed on
both runtimes before entering the monotonic regression corpus. Bounded shrinking
preserves both the original and minimized witnesses.

Incumbent and challenger are rechecked on a common corpus when new cases enter
it. A challenger cannot replace the incumbent if it loses a previous match.
Seeded adaptive search follows the development gate. Every planned case must
resolve and match; required arcs, boundaries, signed/large integer inputs and
Boolean combinations need evidence. Unreachable arcs remain unresolved.

Calls, token caps, repair rounds and wall time are reserved before invocation.
Malformed proposals, duplicate candidates and provider errors consume calls.
Actual usage is recorded separately; missing usage stays unknown. Budget and
no-progress results retain best-so-far code without granting acceptance.

## Artifacts, replay and resume

Host-only artifacts live in the existing ignored results/raw_outputs/srcfa tree:

    run-<uuid>/
      manifest.json, analysis.json
      inputs/                         immutable source, contract, public fixtures
      calls/000001/                   reservation, prompt, completion
      candidates/<digest>/            payload, proposal, parent diff, metadata
      evidence/                       argv, exit classification, timing, output
      oracle/                         replay-stable reference outcomes
      oracle-invalid/                 sticky unresolved-source receipts
      reports/<candidate>/            immutable verification reports
      counterexamples/                confirmed original/minimized witnesses
      checkpoints/                    round state and common corpus
      frozen/<implementation-digest>/ accepted Lean source and freeze receipts
      final/                          atomically published terminal result
        translation.json, proof.json, metrics.json, limitations.json
        corpus_manifest.json, counterexamples.jsonl
        Implementation.lean, frozen.json  # accepted translations only
      events.jsonl, progress.jsonl, sandbox-lifecycle.json

The final directory is published atomically after sandbox cleanup. A crash can
leave an unpublished staging directory, which cannot become an accepted result.
Original expression and generated Lean implementation digests are separate.
Rejected candidates cannot overwrite an incumbent.

    .venv/bin/python -m harness srcfa replay --run results/raw_outputs/srcfa/run-<uuid> --counterexample-id ce-<digest>

Replay requires recorded source, worker, runtime-image and verifier hashes. It
uses new isolated workers and reports CONFIRMED or UNRESOLVED.

    .venv/bin/python -m harness srcfa run --task benchmarks/pure/access/task.yaml --config configs/srcfa/nvidia.yaml --resume results/raw_outputs/srcfa/run-<uuid>

Resume retains charged reservations, counts downtime toward the deadline,
restores the last complete corpus checkpoint and revalidates candidates.
Known unstable or failed reference inputs stay unresolved across rechecks,
case-ID changes and resume; cached successful results cannot hide them.
Interrupted in-flight calls remain charged even when completion is unavailable.
Terminal runs or identity drift require a new run. Abrupt process termination
can be recovered using the existing ownership-checked cleanup command:

    .venv/bin/python -m harness sandbox-cleanup --run results/raw_outputs/srcfa/run-<uuid>

## Tests and status

    make srcfa-test
    make srcfa-integration-test

Integration tests run sequentially: each test owns two 2-GiB sandboxes. They
cover wrong/correct translations, policy/type/build failures, forged output,
timeouts, network/filesystem isolation, boundaries, Python branch denominators,
signed/large integers, Unicode, repair, regression rejection, freeze, replay
and guarded continuation. Fake execution backends exist only in labeled unit
tests; E2E uses a labeled fake LLM with actual Python/Lean workers.

Exit codes: 0 completed validation/probe or accepted translation; 2 invalid
input; 3 infrastructure/provider failure or unverified readiness; 4 unaccepted,
unsupported, budget or no-progress outcome; 130 interrupted. JSON status and
assurance distinguish orchestration, empirical agreement and proof.

See [architecture](architecture.md) and [milestone evidence](milestones.md).
