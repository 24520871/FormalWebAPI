---
name: srcfa-lean-evaluation
description: Translate and repair VAmPI handlers in Lean using compiler, source-execution, coverage, state, exception and proof evidence. Use with SRCFA dataset runs and review of their evaluation records.
---

# Evaluate source-to-Lean translations

Use the public task, immutable source snapshot, trusted interface, declared
abstractions and evaluator feedback. Preserve source bugs unless the task
explicitly requests a security patch. Never use reference Lean implementations,
other runs, expected-answer files or an agent's own claims as the source oracle.
Different Lean programs can implement the same behavior; textual similarity is
not a correctness metric.

| Criterion | Required evidence | Failure record |
|---|---|---|
| Syntactic Correctness | Actual pinned Lean compiler diagnostics | Compiler error, policy rejection, timeout |
| Type Compatibility | Fixed interface elaboration and lossless request/result codecs | Type/domain mismatch |
| Translation Completeness | Required declaration inventory, source/dependency inventory and explicit abstraction limits | Missing implementation or unresolved dependency; declaration presence alone does not prove complete logic |
| Semantic Equivalence | Execute original Python and Lean independently on identical inputs | Replay-confirmed counterexample; tests justify empirical agreement only |
| Behavioral Coverage | Original Python trace against a fixed branch denominator | Uncovered branches; short-circuit and exception scope must be explicit |
| State Transition Equivalence | Compare complete declared pre/post-state projections | State difference, including unaffected records and sensitive fields |
| Exception Equivalence | Compare normal return versus exception and declared exception category | Exception mismatch; two worker failures are not equivalent exceptions |
| Formal Equivalence | Checked theorem relating source semantics to this exact frozen implementation | Unresolved proof obligation; tests or an internal Lean theorem do not establish source equivalence |
| Formal Correctness | Kernel-checked proof or refutation of an unchanged fixed property, with dependency audit | Proof diagnostics, statement drift, invalid witness or UNKNOWN |
| Regression Preservation | Re-evaluate incumbent and challenger on the same monotonic corpus | A previously matching case fails; reject the challenger |

Repair from recorded compiler errors or concrete differences. Keep output within
the declared proposal schema. Recheck both the original and minimized witness
before treating it as confirmed. Retain prior counterexamples and do not weaken
the comparator, interface, coverage threshold, property, source or dependency
contract to increase a score.

Report numerator, denominator, unresolved/unsupported counts, case IDs, artifact
digests and evidence paths. Zero eligible proofs/patches means a null score, not
100%. Never average NOT_RUN/UNKNOWN into passing evidence. Keep compile rate,
case agreement, task acceptance, property decisions and iterative repair success
separate. Comparisons of repair improvement use the same fixed evaluation set.

For VAmPI preserve vulnerable and secure mode behavior independently. The
trusted adapter declares the boundary for auth, JSON-schema validation, regex,
JWT normalization and database order. Do not infer full Connexion/middleware or
unrestricted database equivalence from an in-process Flask handler experiment.
Candidate-visible inputs contain requests and pre-state only; oracle outputs,
coverage labels and evaluator artifacts remain host-owned.
