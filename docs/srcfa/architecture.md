# SRCFA architecture and repository mapping

The existing repo already has a DeepSeek Harness controller, native agent
tools, two-role disposable sandbox lifecycle, pinned Lean project, VAmPI
reference models and dependency/proof auditing, plus static/SkillNet adapters.
These are retained. The dataset-generation pipeline remains a separate existing
workflow; it is not the source oracle for SRCFA.

| Proposed component | Actual repository path | Decision/status |
|---|---|---|
| Host SRCFA state machine | `srcfa/orchestrator.py` | Budgeted translation/repair, non-regressing selection, checkpoint/resume and atomic final publication |
| CLI | `srcfa/cli.py`, `harness/__main__.py` | `python -m srcfa` and `python -m harness srcfa` share the same implementation |
| Experiment config | `configs/srcfa/{dev,nvidia,openrouter}.yaml`, `srcfa/config.py` | Fixed model and explicit loop/verifier budgets |
| Model endpoint/client | Existing `harness/config.py`, `harness/interfaces.py`, `harness/chat.py` | Reuse endpoint contract; static M0–M1 operations never call a model |
| Model adapters and connection check | `srcfa/agents/provider.py`, `srcfa/model_smoke.py` | NVIDIA streaming by default, explicit OpenRouter alternative; host-only, bounded responses, no retries/fallback or verification claims |
| Budget | `srcfa/budget.py` | Aggregate call/token/repair-round/wall reservations; the existing harness budget only limits a trajectory and one response |
| Data contracts/codecs | `srcfa/schemas.py`, `srcfa/serialization.py` | Strict frozen Pydantic models, bounded parsing, duplicate-key rejection |
| Task ingestion | `srcfa/tasks.py` | Bytes and schema only; does not import source on host |
| Reference validation | `srcfa/validation.py` | Optional fresh-process stability checks in isolated workers |
| Source analyzer | `srcfa/analyzer/python_ast.py` | Conservative pure subset, source-digest/span IDs, branch arcs and boundaries |
| Semantic evidence/gate | `srcfa/verifier/{semantic,reports,coverage,selection}.py` | Independent typed outcomes, complete corpus, mandatory obligations and empirical acceptance |
| Case generation/oracle | `srcfa/testing/` | Seeded suites, replay-stable cache, bounded shrinking, monotonic regressions |
| Immutable storage/audit | `srcfa/storage/` | SHA-256 identities, exclusive atomic file publication, private run directories, append-only chained audit |
| Python fixture dataset | `benchmarks/pure/{access,threshold,signed,string_identity}/` | Uses the existing benchmark organization |
| Runtime lifecycle/transport | `harness/sandbox_lifecycle.py`, `harness/sandbox_executor.py`, `harness/sandbox_worker.py` | Reuse owned disposable sandboxes, fixed RPC, bwrap, cgroups, bounded tmpfs, deny-network policy |
| Pinned runtime image | `sandbox/runtime-lock.json`, `sandbox/provision.sh`, `sandbox/templates/` | Existing image digest, no replacement, no runtime downloads |
| Lean template/toolchain | Root `lean-toolchain`, `lakefile.lean`, `lake-manifest.json` | Shared `leanprover/lean4:v4.15.0`; snapshots copy root pins into fresh workers |
| Candidate interface/runner | `srcfa/executors/{templates,lean_driver,sandbox_backend}.py`, `srcfa/verifier/policy.py` | Closed expression AST, fixed signature, compiled Json runner, fresh execution process per case |
| Dependency audit | Existing `CandidateAudit.lean` | Declaration mode reused in M2; records new/unsafe declarations and checks safe axiom closure; M5 fixed-property checking remains separate |
| Replay | `srcfa/replay.py` | Source, verifier, toolchain and image identities checked before real witness replay |
| Reviewed VAmPI assets | `benchmarks/vampi/` | Existing source/provenance/fixtures available; SRCFA endpoint linkage requires M6 |
| Skill providers | `harness/skills.py`, `harness/skillnet_adapter.py` | Existing no/static/actual SkillNet interfaces; SRCFA retrieval/promotion remains M8 |
| Outputs | `results/raw_outputs/srcfa/` | Existing ignored artifacts tree, never mounted into candidate workers |
| Tests/build integration | `srcfa/tests/`, root `Makefile`, `.github/workflows/ci.yml` | SRCFA tests added alongside existing harness tests |

No production fake compiler, execution backend, LLM, or proof checker is added.
The initial unused M1 report skeleton was replaced by the complete strict
translation report in `srcfa/verifier/reports.py`. Existing workflows remain.

## Trust boundaries

The host owns the source snapshot, contract, toolchain/template identities,
fixture inputs, configuration, budgets and artifacts. Ingestion reads
source bytes only. A selected task can contain malicious Python without causing
host execution. Safe file reads use directory descriptors and reject traversal,
symlinks, non-regular files and excess bytes. JSON duplicate keys, NaN/Infinity,
YAML duplicate keys and YAML aliases are rejected.

The model boundary accepts versioned implementation/proof proposals only. There
is no path, command, environment, toolchain or arbitrary patch field. The
implementation payload is parsed into a closed expression AST and Lean is emitted
from that AST. The actual Lean frontend then checks elaboration and dependency
integrity inside an isolated build. Schema validity alone grants no acceptance.
No general-purpose existing harness tool is exposed through SRCFA.

Each candidate identity binds exact implementation bytes, source/task hashes,
trusted template and toolchain identity. Candidate provenance separately records
its parent, model revision, prompt version and iteration. Identical content under
the same verification context is rejected as a duplicate. Repairs save a new
artifact and diff, never replace a parent. Publication uses exclusive hard links
from fsynced temporary files. `candidate.json` is published last as the commit
marker; incomplete directories are not valid candidates. This is host-owned
immutability under the worker isolation boundary, not protection against the
host owner deliberately changing files. Reads recheck source/contract/fixture
snapshots and repair-parent implementation digests.

Runtime separation uses the historical sandbox role names: `agent` now hosts
the reference Python worker and `eval` hosts candidate build/execution. Reference workers receive
only pinned source; candidate workers receive only candidate plus trusted
interface/runner and one input at a time. Neither receives host artifacts,
reference answer keys, provider credentials or held-out corpora. The dataset contains only
public development fixtures; no hidden test split exists yet.

The M3 report validates each typed comparison and its aggregate counters.
Failed or unstable reference arguments are recorded in host-only, immutable
invalid-reference receipts. They cannot become successful cache hits in a later
ranking pass or after resume, including when a case ID changes.
Complete compilation/interface/audit, semantic, coverage and obligation evidence
is required before the M4 adaptive search and freeze can grant empirical
acceptance. `NOT_RUN`, `UNSUPPORTED`, infrastructure failure and partial counts
cannot grant acceptance. M5 must bind the frozen
implementation to fixed proof statements and audit the elaborated environment.

The shared RPC now marks truncated stdout/stderr explicitly. Its synthetic root,
device and proc mounts are read-only; only bounded work/tmp mounts are writable.
Per-candidate workspaces are unmounted/removed by fixed ownership-checked RPC;
the containing disposable sandboxes are also removed on success or failure.
Each build/execution receipt retains fixed argv, timing, exit classification and
bounded diagnostics on the host. All candidate-facing inputs are read-only.

## Budget semantics

`Budget.reserve` is thread-safe and charges initial and repair calls before
invocation. Invalid output and provider failures consume reservations. Call,
input/output token caps, maximum repair round and wall deadline are checked
together; a rejected reservation consumes nothing. Token reservations are
conservative caps, not measured usage or fabricated tokenizer counts. M4 uses
an input token reservation, caps provider output to the reservation, records
actual provider usage separately, and uses remaining wall time for provider and
worker timeouts. Reported usage above its reservation stops the run. Resume
reconstructs charged calls from the persistent ledger and retains the original
deadline, including downtime. No refund or silent retry is implemented.

Round checkpoints and freeze receipts are immutable. Final metrics, corpus,
translation/proof status and accepted Lean source are built in a private staging
directory and published by one rename after cleanup. Incomplete staging
directories remain unaccepted. The generated Lean implementation digest is
separate from the expression-payload identity; both are bound to the frozen result.
