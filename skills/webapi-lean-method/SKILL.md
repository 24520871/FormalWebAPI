---
name: webapi-lean-method
description: Formalize Web API behavior, specify API and state properties, and construct Lean 4 proofs or counterexamples using dependency-ordered modeling and compiler feedback. Use for Web API to Lean tasks, including formalization, verification, patches, and API evolution.
---

# Web API → Lean method

Apply the supplied task contract to the stages below. Run only stages needed
for that task; a proof task with fixed models does not authorize regenerating
them. Deliver the requested Lean submission, with concise execution evidence.

## Select the work

Read the public task and its declared inputs/dependencies first. In the benchmark
workspace these are in `task.json`. Use the declared Lean version, namespaces,
interfaces, output paths, and tool/resource budget.

| Task | Work to perform | Fixed context |
|---|---|---|
| T1 formalization | Stage 1: translate the requested handler and missing dependencies | Supplied common types and interfaces |
| T2 property specification | Stage 2-1 and, where required, 2-2: define properties | Supplied model; do not repair source bugs |
| T3 proof generation | Stage 3: prove the exact requested statement | Supplied model and property |
| T4 patch generation | Stage 3 counterexample, authorized Stage 1 patch, then Stage 3 proof and positive case | Original model and property; only the requested patch delta is editable |
| T5 API evolution | Stage 2 contract delta and Stage 3 retained/new proofs; Stage 1 only if requested | Supplied versions and unchanged contracts |

For other task names, select stages from the requested deliverable. Do not
invent missing requirements, theorem signatures, or abstraction assumptions.
Record ambiguities rather than quietly choosing a stronger or weaker contract.

## Stage 1 — model dependencies before handlers

Trace the requested endpoint to the state/schema types, helpers, and called
handlers it actually uses. Read that dependency closure, not the whole project.
Reuse supplied Lean definitions. For missing definitions, work in dependency
order: records/state → helpers → handler → callers. Group mutually recursive
definitions when required rather than forcing a false acyclic order.

Represent a handler as the prescribed request/state → response/state transition.
Preserve validation order, authentication and authorization branches, return
codes, writes, and failure behavior. A faithful translation preserves bugs;
apply a fix only for an explicit patch task. Record abstractions of databases,
tokens, regex, time, or external services and their limits.

Compile the smallest useful dependency unit before extending it. Compare
representative success, validation, authentication, missing-resource, and
cross-user cases against supplied executable source/tests when available.
Compilation alone does not establish source-to-model equivalence. If a source
execution environment is absent, report that comparison as not run.

## Stage 2-1 — requirements become endpoint contracts

Map each relevant documented requirement to its source location, hypotheses,
observable response, and state effect. Use the explicit task contract first;
then documentation/tests for intended behavior. Use raw source to clarify
unspecified behavior, and report conflicts instead of making spec follow a bug.

Express a property over a handler/result rather than restating its algorithm.
Keep necessary premises explicit (valid schema, authenticated subject, existing
record). Include failure-state preservation and unaffected records/fields when
the requirement calls for them. Ensure a success contract cannot pass solely
because success is impossible; retain a concrete authorized success case where
applicable. A specification may intentionally fail on a vulnerable model.

## Stage 2-2 — shared state properties

When requested, summarize requirements spanning endpoints into state
invariants: ownership/isolation, uniqueness, referential integrity, or permitted
field updates. Record which handlers must preserve each invariant. Prove the
appropriate initial-state and preservation obligations before claiming a
reachable-state invariant. An endpoint theorem alone does not prove a global
property. Do not generate unrelated invariants for an endpoint-only task.

Keep specification and implementation generation independent when the dataset
protocol requires separate sessions. Do not pass an implementation, its repair
diagnostics, or implementation-derived planning notes into a spec/checker
session forbidden from seeing it. Shared artifacts must respect those same
boundaries; a method file is not an exception.

## Stage 3 — prove, check, repair

1. Read the exact target type and the definitions it depends on. Retrieve
   relevant lemmas only from permitted inputs/libraries and successful lemmas
   from this trajectory. Do not import reference solutions or other test runs.
2. Break the proof into useful local obligations. For handler properties,
   follow the actual validation/authentication/lookup/update cases. Supply
   hypotheses to simplification explicitly; do not guess library theorem names.
3. Run Lean on the submission, inspect the first actionable error and its goal
   state, and repair the smallest relevant definition or proof. Preserve the
   fixed statement and model. Retry within the supplied budget; stop repeating
   an unchanged candidate with the same diagnostic.
4. Reuse a helper only after Lean accepts it and its dependencies are checked.
   Within this trajectory, retain its exact statement, assumptions, and import
   context. Do not promote candidate lemmas to a shared corpus automatically.
5. Finish by checking the actual deliverable, not just an imported library:

   ```bash
   lake build
   lake env lean Candidate.lean
   ```

   Adapt the file name to the task. A successful `lake build` may omit a root
   `Candidate.lean` that is not registered as a Lake target. If Lake fails on
   missing tools/dependencies, report an environment failure, not a false goal.

For proof targets, inspect `#print axioms Fully.Qualified.theoremName` in a
separate audit file that imports or contains the candidate. Check the actual
statement against the requested one as well. An available trusted proof auditor
is preferable to this diagnostic; compiler exit code zero alone can still
accompany `sorry`. Do not introduce `sorry`, `admit`, new axioms, or a bypass of
kernel checking. Use only the task's permitted proof dependencies; with this
repository's strict auditor, use `decide`/kernel-checked proofs rather than
`native_decide`, whose native-reduction axiom is outside its policy.

## Failed proof → counterexample or unresolved

Failure or timeout is **unresolved**, not evidence of a bug. If time remains,
seek a concrete input/state satisfying the original premises and violating the
conclusion. Check the witness in Lean, preferably as an explicit theorem/example,
or prove the negation of the **unchanged** closed property with the same
assumptions. A `#eval` result is diagnostic evidence, not a universal proof.

A checked refutation establishes failure in the formal model. Classify it as
an API bug only after confirming intended requirements and translation fidelity,
ideally by reproducing the witness against the source. Keep translation errors,
specification errors, and source bugs separate. Preserve the failed original
goal; a refutation does not fulfill a task that requires a proof of that goal.
For a patch, retain the counterexample and verify authorized success and the
required unchanged behavior in addition to proving the repaired property.

## Deliverable and evidence

In benchmark runs, write `Candidate.lean`; the final Lean block must match that
file. Keep scratch experiments in separate files. Also write
`method-evidence.json` in the workspace with this compact structure:

```json
{
  "method_version": "webapi-lean-method-v1",
  "task_id": "<public task id>",
  "stages_used": ["3"],
  "targets": ["<fully qualified declaration>"],
  "requirements": [
    {"source": "<input path and clause>", "declarations": ["<name>"]}
  ],
  "checks": [
    {"command": "lake env lean Candidate.lean", "exit_code": 0,
     "log": "<workspace-relative saved diagnostic path>"}
  ],
  "outcome": "unresolved",
  "limitations": []
}
```

Fill this with observed results, not the example placeholders. Keep
`requirements` empty for a proof-only task without requirement extraction.
Record tool failures/nonzero exits and unperformed checks in `limitations`.
Use `outcome` = `unresolved`, `candidate_compiles`, `proof_checked`, or
`refutation_checked` according to the evidence; `proof_checked` requires exact
statement and dependency checks in addition to compilation. This file is an
agent report, not an evaluator verdict. Never set benchmark `solved` from it.
