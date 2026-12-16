# SRCFA on original VAmPI endpoints

The dataset preset runs all 14 entries in the processed VAmPI manifest, both
mode 0 (secure) and mode 1 (vulnerable). The five historical T1–T5 task JSONs
are a separate benchmark protocol. No formal_ground_truth directory or reference
Lean implementation is read by the SRCFA endpoint path.

```bash
make srcfa-vampi-setup
# Export NVIDIA_API_KEY in this shell.
make srcfa-run

# Smaller first run, with the same real source/Lean comparison and metrics.
make srcfa-run SRCFA_ENDPOINT=book_get_details
```

The setup command downloads only wheels matching sandbox/vampi-wheels.lock.json.
Existing matching files are reused without network access. Execution uploads
these read-only into the source guest and remains offline. The model runs on
the host through the supplied NVIDIA streaming adapter. The preset is
configs/srcfa/vampi.yaml; use --endpoint repeatedly with the CLI to select more
than one endpoint, or set vampi.endpoints in the config.

```bash
.venv/bin/python -m srcfa run --config configs/srcfa/vampi.yaml --endpoint book_get_details --endpoint user_update_password --tui auto
```

To use the model, URL, credential and response limit already configured in
`harness/config.yaml`, select the OpenAI-compatible preset instead:

```bash
.venv/bin/python -m srcfa run --config configs/srcfa/vampi-harness.yaml --tui auto
```

This uses streaming Chat Completions and forwards the endpoint's
`reasoning_effort` when set. The current preset uses temperature 1.0, top_p 0.95
and full thinking (`enable_thinking: true`, `medium_effort: false`) for NVIDIA
Nemotron. It also enables `force_nonempty_content` for coding-agent responses,
as described in the [NVIDIA model card](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/modelcard).
For an endpoint that returns a canonical model name different from the request
alias, set `model_options.response_model` explicitly. Other response model names
are still rejected.
`model_options.max_response_bytes` bounds the full SSE stream, including repeated
metadata and reasoning, and defaults to 16 MiB for this adapter (maximum 64 MiB).
This preset sets 64 MiB. This transport limit is separate from the response token
cap and task deadline. The local harness configuration uses the documented
32,768-token hosted API output ceiling and a 1,000,000-token context reservation
ceiling; the full context has not been tested against the hosted deployment.
The endpoint loop allows sixteen calls/fifteen repairs, with a 14,400-second task
budget and aggregate allowance for all sixteen maximum-length responses. The per-call
deadline comes from `harness/config.yaml` (1,800 seconds).
This preset disables early no-progress stopping, so successive syntax/policy
failures can consume the remaining repair budget. A rejected challenger's code
and diagnostics accompany the next repair even when the best candidate is kept.

Endpoints run sequentially. With
`vampi.require_evaluation_before_next_endpoint: true`, the next endpoint starts
only after the selected candidate compiles and all planned fixed/adaptive cases
have resolved observations, including confirmed counterexamples. Failing tests
can produce measured scores; incomplete execution cannot. Each endpoint publishes
`final/criteria.json` with all ten criterion records before the next starts.
Formal criteria retain their existing UNKNOWN/NOT_RUN status, and zero-evidence
ratios remain null. Dataset `checkpoints/<number>/` captures scores and task
records after every endpoint. Exhausting repair/time/token budget without complete
evaluation blocks the dataset at that endpoint; `final/status.json` records why.
The service enforces its actual tokenized context
limit; the client reserves the remaining context budget for input and checks
reported usage. Server context errors remain explicit failures, with no fallback.
The preset reads credentials through the existing harness loader and does not
copy them into the SRCFA configuration.

Each endpoint has a separate six-call/five-repair budget, 1800-second deadline,
8192-token response cap, 32 fixed cases and 32 seeded disjoint adaptive cases.
All 14 endpoints can therefore consume up to 84 calls and 14 task deadlines.
Input reservations total 393216 tokens per task; the local context reservation
cap is 65536. These limits differ from the scalar fixture because complete
Python dependency files are included in the prompt. Reservations are conservative
caps, while reported API tokens are recorded separately.

## What executes

The host reads source bytes and ASTs only. A disposable offline Python worker
imports the original VAmPI modules unchanged. It seeds a fresh in-memory SQLite
database and mounts the selected original handler on a Flask test-client route.
Every case runs in a fresh process; successful reference outcomes require two
equal replays and cached results are periodically replayed. Known source failures
stay unresolved, including across case-ID renaming. An infrastructure failure
cannot match a source exception.

The public prompt contains source/dependencies, the route, the evaluation skill,
declared abstractions and a trusted Request → Json → Observation interface.
The model supplies one Lean expression, not a file path or shell command. The
actual Lean term parser checks it before elaboration. Fixed wrappers prevent
changing imports, signature, codecs or the runner. A frontend dependency audit
rejects new axioms, unsafe target declarations and declarations outside the fixed
target namespace. Known generated compiler artifacts are separately checked.
Source and candidate use different VMs; the candidate receives only the projected
request and pre-state, never the source outcome or coverage trace.

The comparator retains JSON types, object fields, list order, status, body kind,
Content-Type, exception class and all user/book columns, including passwords and
book secrets. Confirmed differences are replayed in both runtimes. Bounded
shrinking retains original/minimized provenance and adds new cases to the common
corpus. A challenger losing a previous match is rejected. Accepted code is frozen
before publication; final results are published after sandbox cleanup.

Adaptive cases are also tried when semantic agreement holds but source branch
coverage is incomplete. If coverage still falls short, the run remains
INCOMPLETE_VALIDATION instead of asking the model to alter a source-coverage
denominator it does not control. Unreachable arcs are not silently removed.

## Ten criteria and scores

The criteria are defined in
[skills/srcfa-lean-evaluation/SKILL.md](../../skills/srcfa-lean-evaluation/SKILL.md)
and the host evaluator, never filled in from an agent's own assessment.
Each record has status, numerator, denominator, score, reason and evidence paths.
Scores are ratios in [0,1]; zero eligible evidence yields null.

| Criterion | Evaluation record |
|---|---|
| Syntactic Correctness | Real term-parser/compiler diagnostics |
| Type Compatibility | Fixed interface compilation plus exact result/state codec validation |
| Translation Completeness | Declaration presence, corpus behavior and agreement on exercised source branches; global logic/dependency completeness remains unproved |
| Semantic Equivalence | Full-observation empirical case agreement and replay-confirmed counterexamples |
| Behavioral Coverage | Original handler if-statement arcs; uncovered source branches retained |
| State Transition Equivalence | Complete declared before/after DB projection and state differences |
| Exception Equivalence | Normal return versus exact uncaught exception category |
| Formal Equivalence | UNKNOWN: no checked source-semantics equivalence theorem |
| Formal Correctness | NOT_RUN: no fixed property proof/refutation has been supplied and audited |
| Regression Preservation | Eligible challenger comparisons and lost previous matches |

Compilation task rate, declaration coverage, case agreement, branch coverage,
repair success, regression rate, counterexample confirmation, fixed-suite
improvement and efficiency are aggregated separately. Failed/infra attempts
remain in task denominators; unattempted tasks and unresolved cases are explicit.
Proof decisions, false-safe rate, held-out pass rate and skill transfer gain remain
unmeasured where their prerequisites are absent. No implicit weighted total or
independent Pass@k is invented. Compilation and proof scores are distinct.

```text
results/raw_outputs/srcfa-vampi/run-<dataset>/
  manifest.json
  endpoints/run-<task>/
    manifest.json, inputs/, calls/, candidates/, evidence/
    oracle/, oracle-invalid/, counterexamples/, selections/, reports/
    frozen/, progress.jsonl, sandbox-lifecycle.json
    final/translation.json, criteria.json, metrics.json
    final/report.json, initial-report.json, corpus.json, proof.json
    final/Implementation.lean                  accepted candidates only
  final/scores.json, scores.csv, tasks.json
```

Read a completed aggregate without running the model or executing code:

```bash
.venv/bin/python -m srcfa score --run results/raw_outputs/srcfa-vampi/run-<dataset>
```

q/Ctrl-C interrupts and cleans the active endpoint, then publishes a partial
dataset summary. A failed cleanup prevents starting the next endpoint. The
scalar --resume mechanism is not yet supported for dataset runs; start a new run.
Exit 0 means dataset scoring completed, not that every endpoint passed; inspect
the score denominators and task statuses. Infrastructure/incomplete runs exit 3;
user interruption exits 130.

## Declared limits

This is a parsed-handler experiment with real Flask responses and SQLite state,
not full Connexion middleware or arbitrary HTTP-stack equivalence. Actual source
auth/schema/regex helpers preprocess request dependencies; preserving their
ordering inside the handler remains the model's responsibility. JWT output bytes
and time claims are normalized after signature verification to a subject token.
Uncaught exception messages and framework-generated error HTML are outside the
declared projection. Population randomness and row order are fixed explicitly.
Each case is one request, not a multi-request stateful sequence benchmark.

The existing image supplies Python 3.13.5. Upstream SQLAlchemy 2.0.2 fails to import
on it, so the runtime lock uses SQLAlchemy 2.0.36 and MarkupSafe 3.0.3; all actual
versions and hashes are recorded. The source itself is unchanged. This runtime
is not claimed identical to the upstream deployment. There is no held-out split,
global source proof or source-confirmed security-property verdict in these scores.
ACCEPTED_EMPIRICAL applies only to the recorded contract and tested scope.

For the old scalar path:

```bash
make srcfa-run SRCFA_CONFIG=configs/srcfa/nvidia.yaml SRCFA_TASK=benchmarks/pure/access/task.yaml
```

Validation performed without model scoring: all 14 source handlers executed in
both modes; an actual wrong Lean book model produced confirmed counterexamples;
a known test implementation matched 12/12 inputs and all eight handler branch
arcs. Wrong-type and IO-policy candidates were rejected. Unit orchestration tests
exercise repair, rejected regressions, freezing and score records with explicitly
fake dependencies; these are not NVIDIA performance results.
