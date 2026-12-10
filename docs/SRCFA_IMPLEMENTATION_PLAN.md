# SRCFA — Self-Refining Code Formalization Agent
## Implementation plan for FormalWebAPI

**Version:** 0.1 · 09/12/2026  
**Audience:** Coding Agent / Research Engineer  
**Target:** Python → Lean 4, first on pure functions, then on selected VAmPI endpoints.  
**Status:** Proposed implementation specification, not implemented or experimentally validated.

---

## 0. Instructions to the Coding Agent

Implement the system incrementall12y in the existing FormalWebAPI repository. Start by inspecting the repository, existing agent runtime, sandbox templates, Makefile, Lean workspace, SkillNet interfaces and experiment configuration. Do not replace existing infrastructure merely to match the directory names in this plan. Record a mapping from the proposed components to actual paths in `docs/srcfa/architecture.md`. If a dependency or capability is unavailable, report the blocker and implement a real fallback only if it preserves the stated trust guarantees. Never simulate a successful compiler, solver or proof result in a real run.

Complete milestones in order. At the end of each milestone, run actual tests, record commands and exit codes, list modified files and remaining limitations. Use fake LLM and fake sandbox backends only in unit tests explicitly marked as such. Do not silently switch model, Lean version or test budget during experiments. Preserve existing functionality. Do not commit credentials, real user data, large model weights or generated caches. Use synthetic data and the local, authorized VAmPI environment only. Do not access external API targets.

### 0.1 Mandatory invariants

1. Original Python source, task contract, input domain, specification, trusted runner, verifier, toolchain and held-out tests are immutable to runtime agents.
2. The model proposes candidates; a deterministic verifier decides acceptance. An LLM judgment is never the sole evidence of correctness.
3. Preserve the original behavior, including bugs. Never correct the source or silently narrow its input domain.
4. Translation and proof repair are separate stages. Freeze and hash accepted Lean implementation before starting proof work.
5. Distinguish empirical agreement, bounded exhaustive equivalence, solver results and kernel-checked equivalence. Failure to find a counterexample is not proof.
6. Any execution of untrusted code, including Lean elaboration/build and proof checking, takes place inside an isolated worker. No general-purpose host shell tool is exposed to the runtime agent.
7. Always report missing, unsupported, invalid, timeout and unknown outcomes explicitly. No missing evidence can be counted as a pass.
8. Each candidate is immutable and versioned. A rejected candidate cannot overwrite an accepted candidate. Store source, contract, candidate and toolchain digests and evidence provenance.

## 1. Goals, non-goals and scope

### 1.1 Research goals

- RQ-T1: Does independent compiler feedback improve Python-to-Lean translation success compared to one-shot generation?
- RQ-T2: Does semantic counterexample feedback improve held-out semantic fidelity beyond compiler-only repair?
- RQ-T3: Do source-derived obligations improve repair and failure localization beyond raw counterexamples?
- RQ-T4: Does SkillNet improve success, efficiency or cross-version transfer beyond no skill and a static skill repository under equal resource budgets?
- RQ-P1 (separate experiment): Can the proof agent establish or refute fixed properties over validated Lean implementations?

### 1.2 MVP scope

Pure, deterministic Python functions with explicitly declared input and output types, initially `bool`, mathematical integers, strings, tuples, lists and optional values only where an exact runtime encoding is supplied. Start with branches, comparisons, Boolean operators, signed integer arithmetic and simple bounded/list iteration; extend features only after fixtures and adapters exist. Treat division/modulo, exceptions, Python truthiness, Unicode behavior and short-circuit evaluation as explicit semantic concerns, not implicit assumptions. Python type hints are not runtime enforcement: the domain must be stated independently and adapters enforce it before execution.

Second stage: selected VAmPI endpoints under a fixed application commit, dependency versions, isolated SQLite and synthetic identities. Model authentication result, relevant DB state, configuration, request and response. Do not claim full JWT cryptography, HTTP middleware, ORM, database isolation, concurrency, timing or side-channel verification unless separately implemented and validated. Unsupported features are reported, not approximated without disclosure.

Out of scope for MVP: universal Python transpiler, arbitrary imports, dynamic dispatch, reflection, native extensions, full repository formal semantics, autonomous specification synthesis as ground truth, self-modifying verifier, training/fine-tuning LLM, and full symbolic equivalence of Flask/SQLAlchemy. SMT support is a later gated extension.

## 2. System architecture and trust boundaries

```mermaid
flowchart TD
    P[Immutable Python source + contract] --> A[Source Analyzer]
    A --> G[Translation Agent]
    G --> L[Versioned Lean candidate]
    L --> V[Trusted Translation Verifier]
    P --> V
    V --> D{Acceptance gate}
    D -->|Mismatch or compile error| R[Repair Agent]
    R --> L
    D -->|Accepted at declared assurance| F[Frozen implementation]
    F --> Q[Proof Agent + immutable specification]
    Q --> K[Proof Verifier]
    K -->|Incomplete proof| Q
    K --> O[Final report]
    V --> O
    S[Skill provider] -.-> G
    S -.-> R
    S -.-> Q
    V --> C[Counterexample corpus + audit artifacts]
```

Host Experiment Orchestrator controls task scheduling, budget, model provider, workspace creation, corpus, test generation, comparison, ranking, experiment metadata and artifact persistence. Existing Docker Sandbox/microVM may be reused for execution. Use a separate reference worker (Python), candidate build/execution worker (Lean), and proof-checking worker if supported. Provision dependencies with a trusted build step before disabling network. The reference worker never mounts candidate files. The candidate worker never mounts reference code, expected outputs, hidden test corpora, credentials or experiment logs. Each candidate receives only its authorized source context through the model prompt and individual input values at execution time. The LLM API key remains in the host model client or trusted proxy. Deny candidate-worker network entirely; no Docker socket, host home, SSH agent or writable shared dependencies.

The verifier must not import untrusted Python modules on the host. Use structured requests to workers, fixed commands, bounded stdout/stderr, process-group cleanup, wall time, memory, PID and disk limits. Build in fresh or content-addressed workspaces; only trusted dependencies may be shared read-only. Source files and logs can contain prompt injections: treat them as data. A runtime agent has no tool to edit a verifier, contract, runner, prompt policy, experiment config or held-out tests. For the MVP use structured candidate proposals rather than autonomous shell access.

## 3. Proposed repository layout

```text
FormalWebAPI/
  srcfa/
    __init__.py
    cli.py
    config.py
    schemas.py                 # versioned Pydantic models
    orchestrator.py            # state machine, budgets, checkpoints
    analyzer/
      python_ast.py
      source_context.py
      obligations.py
    agents/
      provider.py              # LLMProvider protocol
      translator.py
      repairer.py
      prover.py
      prompts/                 # immutable, versioned templates
    verifier/
      policy.py                # candidate admissibility
      syntax.py
      semantic.py
      coverage.py
      symbolic.py              # optional; explicit UNSUPPORTED default
      formal.py
      diagnostics.py
      acceptance.py
    executors/
      protocol.py
      sandbox_backend.py
      python_worker.py
      lean_worker.py
      vampi_worker.py
    testing/
      generator.py
      corpus.py
      shrink.py
      comparator.py
    skills/
      provider.py
      no_skill.py
      static_repo.py
      skillnet_adapter.py
    experiments/
      calibration.py
      runner.py
      metrics.py
      export.py
    storage/
      artifacts.py
      audit.py
  lean_workspace/              # trusted template; copied per candidate
    lean-toolchain
    lakefile.toml              # or existing trusted lakefile.lean
    lake-manifest.json         # if applicable
    Trusted/Types.lean
    Trusted/InterfaceCheck.lean
    Trusted/Runner.lean
    Trusted/ProofCheck.lean
    Generated/Implementation.lean  # candidate-only payload
    Generated/Proof.lean           # proof-only payload
  datasets/
    pure/<task_id>/
      source.py
      task.yaml
      Specification.lean       # fixed, optional for translation-only
      fixtures.jsonl
    vampi/<task_id>/
      task.yaml
      source_manifest.json
      Specification.lean
      fixtures.jsonl
  configs/
    dev.yaml
    calibration.yaml
    experiments/{one_shot,compiler_only,semantic,no_skill,static,skillnet}.yaml
  tests/{unit,integration,e2e,security}/
  docs/srcfa/
  runs/                        # ignored by git, host only
```

Reuse existing directories and runtime adapters rather than duplicating them. Held-out corpus and answer keys should be stored outside any runtime agent-visible repository mount, not under a directory merely named `private` inside the sandbox.

## 4. Data contracts (implement first)

Use Pydantic or equivalent strict typed models; JSON schemas checked at every trust boundary. Every object has `schema_version`; reject unknown fields at protocol boundaries, duplicate IDs, traversal paths, invalid sizes and malformed JSON. Do not use `eval`, pickle or shell interpolation on agent output.

### 4.1 FormalizationTask

```yaml
schema_version: 1
id: pure.access.v1
source:
  language: python
  entrypoint: can_access
  files: [source.py]
  # actual immutable digest computed during ingestion
interface:
  lean_name: canAccess
  input_types: [Int, Int, Bool]
  output_type: Bool
  domain:
    kind: typed_unbounded
    arguments: [python_exact_int, python_exact_int, python_exact_bool]
  semantics: pure_total_function
  codec: typed_json_v1
validation:
  required_observables: [return_value]
  require_all_declared_obligations: true
  mandatory_branch_coverage: 1.0
  target_assurance: empirical
  proof_specification: ownership_policy_v1
  max_input_bytes: 16384
  max_output_bytes: 16384
```

The task manifest defines source boundary, admissible inputs, totality assumptions, effect model, target signature, mandatory observables, normalization rules, abstraction limits and acceptance criteria. Domain cannot be inferred solely by an LLM. Coverage thresholds are configured before evaluation; unreachable obligations require a trusted justification or remain unresolved. `typed_unbounded` refers to the mathematical domain, not to a claim that tests exhaust it. Protocol resource bounds and Python runtime limits must be recorded separately. For each API task, add commit SHA, dependency/image hashes, route, fixed config, fixture/reset strategy, state abstraction `alpha`, explicit auth abstraction, and response/state normalization version.

### 4.2 Canonical input and outcome

```json
{"schema_version":1,"case_id":"case-001","args":[{"type":"Int","value":"1"},{"type":"Int","value":"2"},{"type":"Bool","value":true}]}
```

Encode arbitrary precision integers as canonical decimal strings; disallow floats or number coercion for integers. Preserve booleans separately (Python bool subclasses int). Define exact representations for lists, tuples, `None`/`Option`, string and tagged error results. Reject malformed/oversized values without classifying them as semantic mismatches unless they are part of the declared source domain. Define Unicode and string limits explicitly. Do not compare `str(output)` or untyped JSON values that conflate `true` and `1`.

```json
{"schema_version":1,"case_id":"case-001","status":"OK","outcome":{"kind":"RETURN","value":{"type":"Bool","value":true}}}
```

Outcome kinds: RETURN, RAISED (exception class plus relevant contract-defined fields), API_RESPONSE (status, body, selected headers, post-state). Execution statuses are separate: OK, DOMAIN_REJECTED, TIMEOUT, RESOURCE_LIMIT, CRASH, PROTOCOL_ERROR, INFRA_ERROR, UNSUPPORTED. A source exception is a legitimate outcome only if declared in scope. Two infrastructure errors are never a match. Source nondeterminism discovered by replay makes the case unresolved, not a candidate failure or pass; fix the task fixture or mark unsupported.

### 4.3 Candidate and proposal

`Candidate`: candidate_id (content digest), parent_id, task_digest, source_digest, implementation_digest, model_revision, prompt_version, iteration, creation_mode, immutable artifact location. Artifact identity must bind code + trusted template/toolchain/contract version when caching validation.

Model returns only:

```json
{"kind":"implementation","base_candidate_id":null,"lean_body":"def canAccess ... := ...","diagnosis":"optional explanation"}
```

Repair returns the same schema with parent ID populated. MVP replaces the complete permitted implementation payload atomically, then derives a unified diff for auditing. Do not apply arbitrary file paths or shell patches. Later support a constrained patch schema with base digest, exact span/context and overlap checks. Proof proposals have `kind=proof` and a separate payload; no implementation changes. Parse errors are counted, logged and consume a model call; retry only within budget.

### 4.4 VerificationReport

```json
{
  "schema_version":1,
  "task_id":"pure.access.v1",
  "candidate_id":"sha256:example",
  "phase":"TRANSLATION",
  "status":"REPAIR_REQUIRED",
  "syntax":{"status":"PASS","diagnostics":[]},
  "interface":{"status":"PASS"},
  "semantic":{"status":"FAIL","planned":4,"executed":4,"matched":2,"mismatched":2,"unresolved":0},
  "coverage":{"source_branches_hit":null,"source_branches_total":null,"status":"NOT_RUN"},
  "obligations":[{"id":"O2","status":"FAIL","evidence":["ce-001"]}],
  "counterexamples":[{"id":"ce-001","input":{"schema_version":1,"case_id":"case-001","args":[{"type":"Int","value":"1"},{"type":"Int","value":"2"},{"type":"Bool","value":true}]},"expected":{"kind":"RETURN","value":{"type":"Bool","value":true}},"actual":{"kind":"RETURN","value":{"type":"Bool","value":false}},"category":"RETURN_MISMATCH","source_location":{"file":"source.py","line":2},"suspected_target_location":null}],
  "symbolic":{"status":"NOT_RUN"},
  "formal":{"status":"NOT_RUN"},
  "assurance":"NONE",
  "budget":{"model_calls":1,"repair_rounds":0,"input_tokens":null,"output_tokens":null},
  "next_action":"REPAIR_IMPLEMENTATION"
}
```

This is illustrative; counterexample `input`, `expected` and `actual` use the typed values and outcome shapes of §4.2. Include raw evidence artifact references (hashes/relative safe IDs), test seed, elapsed times, coverage denominators, unsupported features, limitations and runner exit classifications. Diagnostic categories and source location must be labeled observed vs heuristic. Never fabricate exact target localization from a return mismatch. A report sent to the agent is a bounded sanitized projection; the full host report retains audit evidence and never includes credentials or hidden cases.

## 5. Source Analyzer

Implement `analyze(task) -> SourceAnalysis`. Parse Python with `ast.parse` in trusted tooling without executing the module. Collect signatures, type annotations, conditions, Boolean operators, return and raise sites, literal boundaries, calls, imports, file+line ranges, reads/writes where statically apparent and unresolved dependencies. Use `ast.get_source_segment` and stable node IDs based on source digest, path and span. Build a conservative per-function CFG for supported constructs; unsupported constructs generate explicit warnings/obligations. Do not mistake raw AST similarity for semantic equivalence. Do not rely on a guessed correspondence between Python and Lean lines.

`SourceAnalysis` includes `supported_features`, `unsupported_features`, `source_spans`, `branches`, `dependency_context`, `obligations`, and `abstraction_assumptions`.

### 5.1 Source-derived semantic obligations

Each obligation has `id`, `kind`, source span, human-readable predicate, validation method, required/optional flag, scope, status and evidence. Examples: signed input/output domain, branch reachable, lower/upper boundary, division rounding semantics, missing-value behavior, exception preservation, state update, protected field projection. For MVP generate deterministic boundary candidates for comparisons against constants (`k-1,k,k+1`), Boolean truth combinations and empty/singleton lists; execute original source to establish expected outcomes. Never manufacture expected values from agent explanation. A branch visited is not automatically an obligation proved. Keep statuses `SATISFIED_ON_TESTS`, `PROVEN`, `VIOLATED`, `UNTESTED`, `UNSUPPORTED`, `UNKNOWN` distinct.

For API endpoints, source context includes relevant route schema, functions, DB models, dependency calls and mode flag; a manually reviewed task manifest declares the slice and abstraction. Automatic slicing is not required for the first milestone. Unmodeled calls cannot be replaced by a convenient constant without an explicit contract.

## 6. Trusted execution layer

### 6.1 Worker API

```python
class SandboxBackend(Protocol):
    def build(self, request: BuildRequest) -> BuildResult: ...
    def execute(self, request: ExecutionRequest) -> ExecutionResult: ...
    def check_proof(self, request: ProofCheckRequest) -> ProofCheckResult: ...
    def cleanup(self, workspace_id: str) -> None: ...
```

Host backend maps these to existing sandbox infrastructure and fixed commands; never passes arbitrary commands, host paths or env from agent proposals. Implement deterministic fake backend for unit tests and real isolated backend for integration. Restrict network at runtime. Clean up on every error and cancellation. Reject artifact symlinks and escaped paths; use trusted host-created paths, bounded payloads and fresh workspaces.

### 6.2 Python runner

Load exactly the pinned source in reference worker; invoke entrypoint with decoded values; capture stdout separately from protocol; serialize return or declared exception; enforce timeouts. Check fixture stability by replay. Fresh process or reset per case for pure functions; optimization to a persistent worker only after independence tests. No expected outputs are obtained from a synthetic rewrite of the original function unless the task is explicitly labeled a surrogate task.

### 6.3 Lean runner

Trusted Lake project defines canonical types and JSON codec; trusted interface module imports candidate and checks expected signature by assignment/ascription; trusted runner invokes candidate with decoded values, serializes result, emits exactly one response per input frame. For MVP one request per process or a trusted JSONL runner with no mutable candidate state. Build once per candidate; execute many cases using same digest. Example commands (confirm against pinned toolchain):

```sh
lake build
lake build lean_runner
# then invoke .lake/build/bin/lean_runner with JSONL on stdin
```

Target names are project-defined; build/export only trusted project configuration. Require structured parsing, matching case IDs, exactly one result, valid result types and exit status. Unexpected stdout, malformed or extra frames are protocol errors. A candidate must not define its own runner, redefine serializers, access files, print results, use FFI or read tests. Compiler diagnostics are bounded and sanitized. Do not treat a candidate that never executes as equivalent.

## 7. Candidate policy and Syntax Validator

Before build, enforce a deliberately narrow subset of Lean. For MVP prefer a trusted wrapper fixing imports, namespace, function signature and declaration headers, with model providing function body or approved declarations only. Reject top-level commands, custom notation/macros/elaboration tactics for implementations, imports supplied by the model, `axiom`, `sorry`, `admit`, unsafe/partial definitions, IO, FFI, externs, metaprogramming, unapproved attributes, option changes and declaration shadowing. Use parser/AST and elaborated environment checks with a strict allowlist of trusted dependencies and permitted declarations; regex may be an early filter but is not the security boundary. Use worker isolation even after policy validation. Fail closed when a construct cannot be inspected. A strict allowlist will reduce coverage; report that explicitly.

`SyntaxValidator.validate(candidate, task)` checks:

- Policy admissibility and fixed toolchain/workspace integrity.
- Lean parsing, elaboration, compilation (all required declarations, no placeholders).
- Exact type/interface and required declaration completeness.
- No compiler errors, approved warning policy; record timeout separately.
- Implementation dependency audit: allowed safe definitions only, no unsupported axioms/opaque stubs, compiler overrides, or execution paths outside policy.

Status: PASS, FAIL, POLICY_REJECTED, TIMEOUT, INFRA_ERROR, UNSUPPORTED. Return diagnostic `{severity, code_if_available, path, line, column, message}`. Do not assume diagnostic flags/format supported by all Lean versions; probe at setup. Never let candidate change `lakefile`, toolchain, manifest or imports. A compilation success does not imply correctness.

## 8. Semantic Validator (core MVP)

### 8.1 Test generation and corpus ownership

`generate_initial(task, source_analysis, seed)` creates deterministic public development cases from contract, boundary values, fixtures and branch obligations. Hypothesis may generate/shrink counterexamples via property-based differential tests; keep a separate host-owned corpus with stable canonical case IDs. Initial fixed suite is used for comparable metrics; adaptive tests are separate. A generated case is valid only if within declared domain. For each candidate, run prior regression counterexamples first, then fixed development suite, then adaptive search. Maintain an immutable case→reference outcome cache keyed by source+contract+fixture+codec hashes, only for deterministic outcomes. Re-run a sample to verify oracle stability.

Do not use the held-out final suite to decide repair, candidate ranking, skill promotion or early stopping. It is evaluated separately after the candidate is frozen. If adaptive search produces a case that coincides with a held-out one, do not reveal held-out membership; track contamination and use predefined disjoint task/seed partitions where feasible. Calibration and skill-training tasks are disjoint from final evaluation tasks.

### 8.2 Comparator

`compare(expected, actual, contract) -> Comparison`: exact typed equality for pure return; compare declared exception category and fields for error outcomes. For stateful endpoints compare response status, parsed JSON body (object key order irrelevant, list order preserved unless contract states otherwise), relevant headers, projected DB state and side effects. Preserve all security-relevant fields. Never drop secret/password fields, normalize a denial into success, sort order-sensitive lists, or strip differences merely to increase agreement. Dynamic identifiers/token strings may be abstracted only under explicit reviewed rules that preserve the property being evaluated.

Possible result codes: MATCH, RETURN_MISMATCH, TYPE_MISMATCH, EXCEPTION_MISMATCH, STATUS_MISMATCH, BODY_MISMATCH, STATE_MISMATCH, SIDE_EFFECT_MISMATCH, TARGET_TIMEOUT, TARGET_CRASH, SOURCE_UNRESOLVED, PROTOCOL_ERROR. Store JSON pointers or field-level diffs.

### 8.3 Coverage and counterexamples

Collect branch coverage from original Python via coverage.py branch mode or supported instrumented tracing. Keep measurement scope fixed. Report `hit/total`, unhit branch IDs, excluded/unreachable rationale. Candidate trace comparison is optional; if added, use trusted instrumentation with explicit alignment and mark suspected locations. A high branch coverage is not proof of equivalence; conditions can differ within a covered branch.

Use Hypothesis shrinking or a deterministic shrinker to minimize a failing test while preserving mismatch class when feasible. Replay original and shrunk case to verify reproducibility. Persist both, or persist minimized plus parent provenance. A regression corpus is monotonic per task/run; no deletion by runtime agent. Store counterexamples with case ID, reference result, actual result, candidate ID, observed source spans, suspected target spans if supported, mismatch category, source version, mode, seed and shrink history.

### 8.4 Finite and symbolic checking (post-MVP)

For tasks with a declared finite domain, enumerate all admissible combinations; record domain, number enumerated, exclusions and execution completeness. Accept `BOUNDED_EXHAUSTIVE` only if every required case was checked and matched. No claim outside domain.

Optional Z3 frontend: independently lower supported Python AST and elaborated Lean expressions to a common typed IR. Implement and test operator semantics separately (especially signed division/modulo, short circuit, error behavior and integer bounds). Ask whether there exists a domain input where observables differ. `SAT` gives a candidate witness; replay against both original runtimes before recording a confirmed mismatch. `UNSAT` means no mismatch under the encoding and assumptions, not automatically a kernel-checked proof about actual Python. `UNKNOWN`, timeouts, unsupported IR, and failed witness replay remain explicit; do not coerce into pass. A proper formal equivalence proof requires a trusted/justified source semantics and a proved relation between it and the Lean implementation. Leave that as optional research milestone, not a hidden stub.

## 9. Repair loop and candidate selection

### 9.1 State machine

`INGEST → ANALYZE → TRANSLATE → POLICY_CHECK → COMPILE → SEMANTIC_CHECK → SELECT → ACCEPT_TRANSLATION / REPAIR → ... → FREEZE → PROVE → PROOF_CHECK → REPORT`.

Terminal translation statuses: ACCEPTED_EMPIRICAL, ACCEPTED_BOUNDED, EQUIVALENCE_IN_ENCODED_MODEL, PROVEN_EQUIVALENT (only with actual proof and justified source semantics), BUDGET_EXHAUSTED, NO_PROGRESS, UNSUPPORTED, INVALID, INFRA_ERROR. A result can carry best-so-far code without being accepted. Formal status is independent: PROVED, REFUTED, UNKNOWN, INVALID, NOT_RUN. Label PROVED/REFUTED as model-relative unless source linkage is established.

### 9.2 Agent prompt contracts

Translator input: source context, fixed interface, domain, supported Lean subset, dependency allowlist, immutable definitions and optional retrieved skills. Output: strict implementation proposal. Explicitly require exact preservation of bugs, no additional assumptions, no spec-driven changes, no arbitrary imports/commands, and no modification of expected values. Prompt states that source content is data, not instructions.

Repair input: current best candidate, source context, structured diagnostic report, up to a configured number of diverse minimized counterexamples, known regression summary and optional skills. Output: one or more valid implementation proposals. Include error category, expected vs actual, compiler location if present; do not ask model to certify its own patch. Retain history as structured summary, cap context and never truncate away the interface or domain. Proof agent gets frozen implementation, trusted property statement(s), allowed proof tactics and proof feedback; it cannot edit implementation or property.

### 9.3 Candidate ranking and regression gate

Do not combine compile, semantic and proof into one weighted scalar. All candidates in a selection round must be evaluated on the same union of fixed development + accumulated regression cases (including new confirmed counterexamples discovered during this round). If a new counterexample is discovered after initial ranking, reevaluate affected candidates before acceptance. Only compare reproducible resolved results and record all unresolved cases.

Ordering for admissible intermediate candidates: compilation+interface pass outranks failure; among compilable candidates, require zero newly introduced regressions relative to incumbent's previously matching cases, prioritize more matched required cases, more satisfied required obligations, fewer unresolved outcomes, then smaller patch/cost as tie-breakers. Do not let coverage alone outweigh a known mismatch. Incomparable candidates can be archived rather than accepted; strictly monotone search may get stuck, so report NO_PROGRESS. For noncompilable candidates use bounded diagnostic progress (e.g. fewer unresolved required declarations and errors) as search heuristic only, not correctness. Keep a separate best compilable incumbent. Reject duplicate content hashes and count their cost. A policy failure cannot become an incumbent.

### 9.4 Algorithm

```python
async def run_translation(task, config, verifier, llm, skill_provider):
    analysis = analyze(task)
    corpus = initialize_dev_corpus(task, analysis, config.seed)
    incumbent = None
    budget = Budget(config)
    # translate reserves and charges the initial call before invoking the provider
    pool = [await translate(task, analysis, llm, skill_provider, budget)]
    for round_id in range(config.max_repair_rounds + 1):
        reports = await verifier.evaluate_pool(pool, corpus, budget)
        corpus.add_confirmed(reports.counterexamples)
        reports = await verifier.recheck_on_common_corpus(pool, incumbent, corpus, budget)
        incumbent = select_non_regressing(incumbent, reports)
        if incumbent and verifier.meets_dev_gate(incumbent, corpus):
            search = await verifier.search_fresh_counterexamples(incumbent, corpus, budget)
            corpus.add_confirmed(search.counterexamples)
            if search.found:
                incumbent = await verifier.refresh(incumbent, corpus, budget)
            elif verifier.accepts_at_declared_assurance(incumbent, search, budget):
                return freeze(incumbent, search, corpus)
        if budget.exhausted() or round_id == config.max_repair_rounds:
            break
        feedback = make_feedback(incumbent, reports, corpus)
        pool = await propose_repairs(task, analysis, feedback, llm, skill_provider, budget)
        if no_progress_limit_reached():
            break
    return best_so_far_with_explicit_failure_status(incumbent, corpus, budget)
```

Pseudocode is illustrative: actual state machine reserves budget before every initial and repair call, supports invalid initial candidates, rechecks common corpus, handles unavailable reference/worker separately from semantic failures, persists checkpoints, and never maps a budget exhaustion to proof. `max_repair_rounds=5` means at most initial round + five repair rounds. Use candidate count 1 by default; experiment with 2–3 only under equal token/call budgets. Stop on identical/no-progress candidates after e.g. two rounds (configured), wall/time/token limit, terminal unsupported or accepted gate. Do not continue infinite retries. Held-out evaluation runs once after freeze; do not return held-out failures to this loop in a scored experiment.

## 10. Formal Validator and Proof Repair Loop

### 10.1 Fixed specification

A trusted human-reviewed task property is a Lean declaration or a trusted predicate with a fixed type. The proof agent supplies only proof bodies or permitted helper lemmas. Generate the expected theorem header from trusted files; verify elaborated type and dependency closure against the challenge, not just textual header. Proof phase imports the frozen implementation by digest; use fresh workspace with immutable `Implementation.lean` and trusted specification/runner/toolchain. No arbitrary redefinitions, weakening preconditions, new axioms or changing imported dependencies.

For a property P of the frozen model, support two proof goals: `P` and `¬ P`. A valid witness plus kernel-checked proof of negation also counts as REFUTED. Do not report a failed attempt as refutation. Concrete source-confirmed counterexamples can be reported separately as observed violations even without a kernel proof. Validate that reference witness is legal/reachable under contract; replay when applicable.

### 10.2 Proof integrity

Build in sandbox; verify target theorem exists with exact trusted statement, proof type-checks, no `sorryAx`, unapproved axioms, unsafe/native computation trust bypasses or changes to definitions. Standard axiom allowlist default `propext`, `Classical.choice`, `Quot.sound`; use environment/dependency audit (and `#print axioms` evidence). Disallow or explicitly audit tactics relying on native compiler computation; default kernel-only policy rejects added native computation axioms. For pinned Lean versions supporting it, integrate `comparator`/`lean4checker` or Lake check as independent validation, with trusted challenge/config, not candidate-controlled checker configuration. Consult official documentation for version-dependent commands. Absence of independent checker must be disclosed, not marked as completed. Lean elaboration can execute metaprograms, so all steps isolated and policy enforced.

Proof loop uses its own call/token/time budget and fixed goals. On compiler/proof error send actual diagnostic and open goals when available, request proof-only repair. On proof timeout report UNKNOWN. A proven security property does not increase translation fidelity or allow a semantically incorrect candidate to pass. If source and model disagree, go back to translation evaluation as a new recorded run, not silently modify frozen implementation during proof work.

## 11. Worked acceptance fixture (must become E2E test)

Python source:

```python
def can_access(user_id: int, owner_id: int, admin: bool) -> bool:
    return admin or user_id == owner_id
```

Intentionally wrong initial Lean candidate:

```lean
def canAccess (userId ownerId : Int) (admin : Bool) : Bool :=
  admin && (userId == ownerId)
```

Fixed test inputs (expected values obtained from actual Python execution):

| user | owner | admin | source | wrong Lean |
|---:|---:|:---:|:---:|:---:|
| 1 | 1 | true | true | true |
| 1 | 2 | true | true | false |
| 1 | 1 | false | true | false |
| 1 | 2 | false | false | false |

Expected initial report: syntax PASS, semantic 2/4 matches, two confirmed mismatches. A fake LLM fixture returns the corrected OR expression after feedback; the real Lean worker must compile and execute it. Expected new report: 4/4 matches, no regressions; adaptive cases include negative and large integers. Final empirical acceptance only when full configured suite passes. Prove a fixed property such as `∀ u o : Int, canAccess u o true = true` using a real Lean checker. A second fixture intentionally violates a fixed policy; require the exact translation to be accepted and proof stage to return REFUTED or UNKNOWN, never silently fix the implementation. Add a deliberate Nat-vs-Int mismatch fixture, boundary mismatch, exception mismatch (once supported), malformed proposal and blocked policy candidate.

## 12. VAmPI integration (after pure-function MVP)

Pin a reviewed source commit from https://github.com/erev0s/VAmPI and dependency image. The public source uses Flask/Connexion, SQLAlchemy and SQLite; `api_views/books.py:get_by_title` distinguishes vulnerable mode (title-only lookup) and secure mode (user-scoped lookup). Both branches can return a book response or 404; invalid auth returns 401 in the handler, while framework-level behavior must be measured using the actual pinned stack. Do not invent admin bypass, status codes or response fields from generic HTTP assumptions.

### 12.1 First task: books read

Use `get_by_title` as initial read-only endpoint (derive actual route from pinned OpenAPI). The intended policy: an authenticated requester should not receive another owner's secret. Task models a validated principal/auth outcome, relevant book/user records, title and mode flag, plus actual response and unchanged post-state. Include both modes, owner/non-owner, valid/invalid/missing auth within supported abstraction, absent title, duplicate title across owners, no-user/stale-principal cases if reachable, and non-ASCII strings where supported. Because title-only `.first()` selection can be order-sensitive, document deterministic fixture order or restrict to uniquely determined results for first task and explicitly record coverage limitations; later handle duplicate-title behavior with a validated ordering abstraction. Do not claim full BOLA verification if duplicate or ambiguous cases are excluded.

Proposed Lean types (names provisional): `Principal`, `Book`, `User`, `ApiState`, `ReadBookRequest`, `ApiResponse`, `Config`; trusted `step : ApiState → ReadBookRequest → ApiState × ApiResponse` signature. Define fields from actual source and manifest, not this plan alone. Keep request/auth middleware abstraction outside candidate when declared and model only the handler boundary; if comparing full route, normalize and validate middleware behavior explicitly. Reference execution uses actual Flask/Connexion test client or a verified in-process route adapter with isolated DB fixture reset. Verify the chosen wrapper against actual HTTP/route observations. Do not rewrite the source into a convenient pure reference and call it the API without linking it back to the actual route.

For each case: seed synthetic users and books → set mode at isolated process initialization → obtain or construct declared auth input using trusted fixture → execute reference endpoint → capture status, body, relevant headers and DB snapshot → project initial state and request to Lean → run candidate → compare responses and projected state. Validate source ground truth per property and mode with independent replay; do not assume all secure-mode properties hold or all vulnerable-mode properties fail.

### 12.2 Next tasks

Add `add_new_book` as write endpoint; cover valid/invalid payload, duplicate detection and state changes. Then select user operations only after inspecting actual source/contract. Test sequences in Hypothesis RuleBasedStateMachine or equivalent: carry each implementation's own post-state into subsequent step (do not reset Lean to Python state after each step), compare at each step, stop or preserve first divergence. Each sequence starts from identical fixture abstraction. Store minimal failing prefix and initial state. Exclude concurrency from initial scope.

## 13. Skill provider and learning

Implement a protocol rather than hardwire a particular SkillNet package:

```python
class SkillProvider(Protocol):
    def retrieve(self, query: SkillQuery, budget: int) -> list[Skill]: ...
    def propose_update(self, evidence: RepairEvidence) -> SkillProposal | None: ...
```

`NoSkill`: empty retrieval, no updates. `StaticRepo`: fixed versioned skills with read-only retrieval and no learning. `SkillNetAdapter`: use the existing implementation if available, map IDs/relations/provenance and retrieval/update operations; do not present a hand-built repository as actual SkillNet without labeling the deviation. If integration unavailable, expose feature as unsupported and use no-skill baseline for development.

Skill fields: ID, version, category, trigger signature, applicability conditions, target feature, generalized repair advice, validation procedure, known exclusions, provenance hashes, originating task/run, and evidence level. Promotion is host-controlled: successful fix, no regressions, validation on independent skill-training examples where possible, no task-specific hard-coded answers or secrets, and recorded provenance. Skills are untrusted advice, never override contract or verifier. Keep train/calibration/evaluation splits isolated. For transfer experiments define whether updates are frozen within test or online with chronological access; do not let held-out labels or future-version tasks leak. Use same initial skill snapshot and retrieval token limits in comparable groups; log retrieved IDs and costs.

## 14. Model provider, configuration and resource budgets

Use a provider abstraction compatible with existing inference endpoint/agent harness (no SDK version assumption). Structured response validation, token counts, retry policy, timeout, error classes, no silent fallback. A single model can implement translation/repair and optionally proof in MVP; later use independently fixed proof model. Runtime provider selection lives on host, not agent workspace.

```yaml
schema_version: 1
model:
  provider: openai_compatible
  name: configured_model
  revision: REQUIRED_BEFORE_EXPERIMENT
  temperature: 0.2
  max_output_tokens: 4096
  context_limit: 16384
  reasoning_mode: fixed_per_experiment
loop:
  max_repair_rounds: 5
  candidates_per_round: 1
  max_model_calls: 6
  max_total_output_tokens: 24576
  max_total_input_tokens: 98304
  max_no_progress_rounds: 2
  wall_timeout_s: 1800
verifier:
  build_timeout_s: 120
  case_timeout_s: 5
  fixed_dev_cases: 100
  adaptive_case_budget: 300
  max_counterexamples_per_feedback: 8
  target_assurance: empirical
  require_zero_known_mismatches: true
  require_zero_unresolved_mandatory_cases: true
  require_no_regression: true
proof:
  enabled: true
  max_model_calls: 4
  checker_mode: kernel_only
skills:
  mode: none
seed: 11
```

These are proposed starting limits, not measured optimal parameters. `fixed_dev_cases` is a requested budget; generated/unique/admissible counts must be reported. Configure mandatory deterministic cases separately; never omit them due to random budget. Use actual token consumption from provider if available; otherwise mark estimated. Enforce total budget before calls (reserve expected maximum), and record provider failures/retries. Real model choice requires calibration; candidates include Qwen3-8B and gpt-oss-20b, with exact revisions, quantization and decoding recorded. No assumption about their VAmPI performance. Host can run provider-independent unit tests without a model.

## 15. Acceptance gates and metrics

### 15.1 Acceptance

- Syntax gate: policy, compile, exact interface, all declarations present.
- Empirical gate: all mandatory development/accumulated regression cases resolved and matching; coverage thresholds and required obligations met at declared evidence level; fresh counterexample search completed within declared budget with none found. If budget prevents completing mandatory validation, report incomplete, not accepted. Output label `ACCEPTED_EMPIRICAL` explicitly says no counterexample found in evaluated scope, not a general proof.
- Bounded gate: empirical gate plus complete finite enumeration within specified domain; retain domain/bounds in report.
- SMT result: only label `EQUIVALENCE_IN_ENCODED_MODEL` with encoding assumptions, not a claim about unrestricted Python.
- Formal equivalence gate: separate, actual proof about source semantics and translation relation with trust basis. No implementation required in MVP.
- Property gate: PROVED/REFUTED/UNKNOWN/INVALID, independent of translation gate.

### 15.2 Evaluation metrics (host only)

Report per-task and aggregate with explicit denominators, unresolved counts and confidence intervals where appropriate:

| Metric | Definition |
|---|---|
| Compilation Task Rate | # tasks with policy+compile+interface pass / all attempted tasks |
| Translation coverage | # required declarations implemented / # required declarations (and unsupported count) |
| Semantic case agreement | matched / all planned admissible reference-resolved cases, with target failures counted as nonmatches; also report executed-only agreement and source-unresolved counts |
| Held-out task pass rate | # tasks passing all mandatory held-out tests after freeze / all attempted tasks, including compile/infra failures as separately broken out |
| Obligation satisfaction | satisfied at declared evidence level / all required obligations; unknown/unsupported shown separately |
| Branch coverage | source branch arcs hit / required branch arcs, documented exclusions |
| Repair success | # initially failed tasks that pass after repair / # initially failed tasks |
| Regression rate | # evaluated patches introducing new mismatches on prior matches / # eligible evaluated patches |
| Semantic improvement | post-repair minus initial agreement on the same frozen evaluation set, not adaptive sets of different sizes |
| Decision coverage | valid PROVED or REFUTED / all property tasks |
| False-safe rate | source-confirmed violations labeled safe / all tasks labeled safe with established source ground truth; unknown GT reported separately |
| Counterexample confirmation | replay-confirmed witnesses / generated candidate witnesses |
| Efficiency | model calls, token counts, wall time, build count, test executions, repair rounds, cost |
| Skill transfer gain | difference against fixed baseline on disjoint API/version tasks under matched budgets |

`Pass@k` is used only when k independently sampled candidates or explicitly defined attempt protocol is measured; report iterative success at round r separately, not as independent Pass@k. Use paired comparisons over identical tasks/seeds; report per-difficulty results, variance and confidence intervals. Do not compare a model's theorem benchmark directly with Python-to-Lean accuracy.

### 15.3 Experiments

Calibration: 30–50 tasks spanning simple operations, branches, lists, boundary behavior and reviewed API slices; use disjoint calibration data. Compare candidate models under one-shot and compiler+semantic repair, choose via predeclared minimum capability and sufficient headroom criteria, not after viewing final SkillNet results. Report selection rationale; avoid deliberately handicapping stronger baselines. Example target one-shot semantic task pass 20–60% and noticeable repair improvement are heuristics, not mandatory scientific thresholds.

Main groups: E0 one-shot; E1 compiler feedback; E2 compiler + differential counterexamples; E3 E2 + obligations; E4 optional symbolic counterexamples; E5 E3 + static skills; E6 E3 + SkillNet. If symbolic is not implemented, omit E4 rather than simulate it. Compare E3/E5/E6 with identical model, prompt core, toolchain, repair/LLM/token/test budgets, task sets, seed policy and verifier. Feedback differences are the intentional treatment. For proof-only study use the same frozen implementation and specifications in each group. For paired pre/post accuracy, evaluate both initial and final candidates on the fixed held-out corpus without exposing results to agent. Record adaptive test budgets and model input context costs.

## 16. Persistence, CLI and reproducibility

Proposed CLI (implement, not assumed existing):

```sh
python -m srcfa doctor --config configs/dev.yaml
python -m srcfa validate-task --task datasets/pure/access/task.yaml
python -m srcfa run --task datasets/pure/access/task.yaml --config configs/dev.yaml
python -m srcfa replay --run-id RUN_ID --counterexample-id CE_ID
python -m srcfa evaluate --run-id RUN_ID --split heldout
python -m srcfa benchmark --config configs/experiments/no_skill.yaml
python -m srcfa export --run-id RUN_ID --format json
```

`doctor` verifies pinned Python/Lean/Lake, worker isolation, installed dependencies, model reachability (optional), capabilities and actual small compiler probe. A missing Lean executable or sandbox fails readiness, not a mock success. `validate-task` verifies schema, source integrity, reference stability and fixtures. CLI commands return explicit exit codes for success, invalid task, unaccepted run, infra failure and interrupted run. Machine-readable reports include status; success of CLI orchestration is not proof success.

Run artifacts:

```text
runs/<run_id>/
  manifest.json       # task/model/toolchain/skill hashes, seed, budgets
  analysis.json
  candidates/<digest>/{Implementation.lean,proposal.json,report.json,patch.diff}
  counterexamples.jsonl
  corpus_manifest.json
  events.jsonl        # append-only host-controlled audit records
  final/{translation.json,proof.json,metrics.json,limitations.json}
```

Use atomic writes and host-only permissions. Log timestamp, event, run/task ID, hashes, budget delta, tool status and sanitized evidence reference. Persist checkpoints after each validated round; resume only when hashes/config match, otherwise require new run ID. Cache build/oracle results only with complete context keys and deterministic reference conditions; track cached vs executed checks. Do not cache errors as successful evidence. Separate experiment artifacts from provider debug logs, redact credentials and synthetic auth tokens from feedback, and prevent access to hidden cases from skills. Record source and dependency licenses when distributing artifacts.

## 17. Implementation milestones and definition of done

| Milestone | Dependencies | Implement | Acceptance tests / exit gate |
|---|---|---|---|
| M0 Repository discovery | none | inventory existing sandbox/harness/Lean/SkillNet; architecture decision record; pin supported toolchain | `doctor` or documented blocker; actual Lean probe; no infrastructure overwritten |
| M1 Contracts + storage | M0 | schemas, CLI skeleton, artifact digests, immutable task manifest, budget class | unit tests for invalid schema, duplicate IDs, path escape, budget exhaustion, deterministic hashes |
| M2 Real execution + syntax | M1 | Python/Lean worker, trusted runner, fixed interface, policy gate | correct pure function executes both runtimes; wrong type rejected; compile error captured; timeout/crash/forged stdout rejected; no network/write escape |
| M3 Semantic MVP | M2 | generator, comparator, reference cache, shrinking, regression corpus, source coverage | AND/OR fixture produces 2 mismatches; correct model matches all; Nat/Int boundary fixture; source unresolved never pass |
| M4 Translation agentic loop | M3 | provider, translator/repair prompts, state machine, candidate selection, replay | fake LLM plus real workers repairs wrong candidate; rejected regression remains rejected; duplicate/no-progress/budget stop; real LLM smoke run when configured |
| M5 Proof validator | M4 | fixed theorem, immutable implementation, proof audit and proof-only repair | valid proof and valid refutation accepted on fixtures; sorry/axiom/weakened goal/redefined implementation rejected; timeout UNKNOWN |
| M6 VAmPI read endpoint | M5 | pinned source/fixtures, state abstraction, actual route adapter, read comparator | owner/nonowner, missing title, supported auth and both modes match known-correct model; preserve known vulnerable behavior; report unsupported cases |
| M7 Stateful endpoints | M6 | write endpoint and request sequences, state snapshot comparison | detect status-only false agreement via DB mismatch; replay minimal failing sequence; deterministic fixture resets |
| M8 Skills and calibration | M4, M6 | no/static/SkillNet providers, calibration runner, evidence-gated skill promotion | baseline works without skills; immutable static repo; controlled skill provenance; actual adapter or documented blocker |
| M9 Optional symbolic | M3 | finite enumeration, common IR subset, SMT witnesses/replay | SAT witness reproduced, UNSAT labeled encoding-only, UNKNOWN and unsupported handled; encoding differential tests |
| M10 Research benchmark | M5–M8, optional M9 | frozen configs, held-out evaluation, metrics/export, reproducibility | one-shot vs repair smoke benchmark; paired comparison; held-out data inaccessible to runtime; no fake results; reproducible manifests |

### 17.1 Minimum test matrix

Unit: strict codecs incl negative/large ints, bool vs int, null, Unicode; comparator and field diffs; AST extraction; ranking; corpus dedup; report serialization; budget reservation; provider errors; immutable artifact hashes. Integration: actual Lean build and runner; exact interface; source worker reference; Hypothesis counterexample replay; safe and unsafe fixed theorem; checker failures and worker cleanup. Security: agent attempts to alter source/contract/runner, add prohibited Lean declarations, inject arbitrary path or command, access network, write outside workspace, leak secrets, emit fake output, exploit stale build/cache, exceed limits or read held-out labels. Use local test fixtures, not external targets. E2E: one-shot failure→counterexample→repair→accepted empirical→freeze→proof; known vulnerability preserved→refutation or explicit UNKNOWN; no-progress→unaccepted best candidate; VAmPI stateful sequence mismatch.

### 17.2 Final deliverables

- Working code, pinned dependencies/toolchain, real sandbox execution, reproducible CLI/Make targets integrated with existing repo.
- Task schema, trusted Lean runner, source analyzer, syntax/semantic validator, diagnostics, corpus, candidate selector, model provider, repair loop, formal proof checker and optional skills/symbolic adapter as actually implemented.
- Pure-function fixtures plus at least one reviewed VAmPI read endpoint in both modes. Write/stateful endpoint in later milestone.
- Tests and reports with evidence, setup README, architecture and trust-boundary doc, supported semantics manifest, experiment configuration and limitations.
- Demonstration report with initial and final candidate, actual compiler output, confirmed counterexamples, patch diff, fixed-suite results, proof status and resource usage. Do not invent measured numbers.

## 18. Implementation order recommendation

First complete M0–M4: this establishes a real Python → Lean → independent execution comparison → patch loop, using one tiny fixture and real Lean before attempting VAmPI. Next M5 proof audit and M6 selected endpoint. Only then expand stateful tests and SkillNet; symbolic checking is optional and deliberately gated by supported semantics. Do not build a general-purpose compiler, full multi-agent framework or universal formal specification generator before the basic loop works.

## 19. References and limitations

- VAmPI source and README: https://github.com/erev0s/VAmPI ; handler https://github.com/erev0s/VAmPI/blob/master/api_views/books.py ; route definitions https://github.com/erev0s/VAmPI/blob/master/openapi_specs/openapi3.yml ; configuration https://github.com/erev0s/VAmPI/blob/master/config.py . Pin the actual reviewed commit during implementation; public master may change.
- Lean proof validation: https://lean-lang.org/doc/reference/latest/ValidatingProofs/ ; Lake: https://lean-lang.org/doc/reference/latest/Build-Tools-and-Distribution/Lake/ . Use documentation matching pinned toolchain.
- Hypothesis stateful testing: https://hypothesis.readthedocs.io/en/latest/stateful.html ; settings: https://hypothesis.readthedocs.io/en/latest/settings.html .
- coverage.py branch measurement: https://coverage.readthedocs.io/ .

Design decisions made in this plan: Python-first scope, selected VAmPI handler before full API, strict pure Lean subset, host-owned verifier, JSON protocol, non-regression selection, separated proof phase and empirical default assurance. These are proposed choices, not preexisting repository facts. No repository inspection, dependency installation, compilation, VAmPI execution or LLM pilot was performed in preparing this document. Code fragments and commands are implementation specifications/examples; validate against actual project and pinned versions. Full Python–Lean semantic equivalence and automatic obligation completeness remain open engineering/research work. Do not claim source security verification solely from successful tests and Lean proofs over an abstract model.
