# VAmPI ground-truth verification

## Artifacts

- Source commit: `f16052dce83f05847133ec98f01c5193a41de7d8`.
- 14 operation slices (`spec.yaml`, exact `handler.py`, provenance).
- Model-derived schema, 5 populated T1–T5 task records, explicit T5 contract delta.
- 15 VAmPI Lean library source files, including its root module and replay adapter.
- A single root Lake workspace builds both WebApiBench and VampiFormal on 4.15.0.
- Vendored Python source is retained; no nested Git repository is required.

## Results

| Check | Result |
|---|---|
| `lake build` at repository root | PASS, Lean 4.15.0, both WebApiBench and VampiFormal default targets |
| `lake env lean benchmarks/vampi/tools/audit_vampi.lean` | PASS, 696 kernel-safe declarations checked, including 175 theorem declarations (also generated equations/instances) |
| Property import boundary | PASS; only Common + Invariants are loaded, no V1/V2/fixtures/reference proofs |
| Allowed theorem dependencies | Only standard `propext`, `Classical.choice`, `Quot.sound`; no project axiom or incomplete-proof escape |
| Source/Lean differential replay | PASS, 43/43 cases, status + normalized wire body + complete users/books |
| Header parser / single-character splitter vs Python | PASS, 13 header + 7 delimiter cases |
| Shared toolchain/metadata and core-only lockfile | PASS; no per-benchmark Lean configuration |
| Processed JSON/YAML, source slices, task references | PASS |
| Standalone original T5 Lean contract | PASS |
| `sorry` / `admit` in ground-truth Lean files | No occurrences |
| Candidate proof checker regression tests | PASS, 24 CLI/Lean integration tests |
| Candidate checker on existing patched-password theorem file | PASS, requested theorem is newly elaborated and dependencies audited |

Full replay details and runtime versions: [`vampi_validation.json`](vampi_validation.json).
Python replay used Python 3.10.22 and upstream Flask/SQLAlchemy/PyJWT/jsonschema
pins, with Werkzeug 2.2.3 for compatibility. It imports original handlers/models
unchanged, substitutes only bootstrap/config and symbolic JWT byte names, and
uses an in-memory SQLite database.

## Baseline migration

The previous Lean 4.8.0 audit (649/162) is superseded by shared Lean 4.15.0
(679/170). Property statements and proof bodies are retained. The 4.15 library
`String.splitOn` implementation prevented direct kernel reduction of some
concrete `rfl`/`decide` examples. A structural single-character splitter now
implements the same explicit delimiter operations in token parsing and V2
email validation. Edge observations are compared against Python; no security
assumption or native-reduction axiom was added to make the port pass.

## Property separation (A1)

The property module previously imported V1.Main and V2.Books, transitively making
the patched Users handler available to a T4 property input. It now imports only
Common.Views; user/book response projections moved there and V1 retains aliases.
Proofs and replay import their concrete models explicitly. Policy meaning,
proof bodies and handler behavior are preserved. The shared projections added
two declarations, changing the audit at that step from 679/170 to **681/170**.
The later RegexDoS/JWT translations raise the current total to **696/175**.

`check_property_boundary.lean` passes for the isolated property input and rejects
an injected V2 dependency. A Lean probe importing the exact T4 V1 + property
context can access the vulnerable handler and policy, but fails to resolve the
patched handler. The verifier records `property_import_boundary: PASS`.
Candidate-workspace isolation/allowlisting remains a separate step.

## Candidate proof checker (B)

The regex-only checker discarded its boolean result and exited 0 for incomplete
proofs. It now invokes `CandidateAudit.lean` through the shared Lake environment.
Exit codes are 0 for acceptance, 1 for rejection/compiler/tool/timeout failure,
and 2 for CLI usage errors. Anonymous typed proof examples are retained as named
theorems in the frontend so their proof terms can be audited. Comments/strings
containing keywords do not cause rejection.

All new axioms are rejected. New safe declarations, including private helpers,
are audited transitively with the standard axiom allowlist. Tests cover sorry,
admit, direct sorryAx, imported axioms, native-reduction axioms, early exit,
missing/imported targets, kernel-bypass option, compile errors and timeout.
Twenty-four integration tests pass; the checker also accepts the actual
ground-truth Proofs file with the patchedPasswordOwnerOnly target.

This establishes completeness/dependency checks, not task-statement matching
or an OS/import sandbox for arbitrary candidate metaprograms.

## Security evidence

- V1 password BOLA: cross-account password change and formal policy negation.
- V1 book BOLA: cross-owner secret disclosure and formal policy negation.
- V1 mass assignment: boolean and truthy-string admin assignment; registration
  → login → admin deletion trace; formal unsafe-registration theorem.
- V1 public debug password disclosure, enumeration, raw SQL injection witness.
- V1 email negative control: mismatched URL still updates only token owner's
  email. Mutation isolation is proven; stronger path consistency is disproven.
- V1 RegexDoS: exact vulnerable regex plus an abstract backtracking cost model
  (`2^n` partitions). This is not a Python timing proof or an end-to-end ReDoS
  bound.
- V1 JWT weak key: attacker-created token accepted with the known key, plus a
  forged-admin-token deletion witness.
- V2 ownership, registration, diagnostic-output and frame proofs, plus positive
  authorized examples for password/email/book/deletion/registration.

These results are scoped to the handler/persistent-state abstraction documented
in [`MODELING.md`](../../formal_ground_truth/MODELING.md). Finite replay is not a
universal Python-to-Lean refinement proof; the RegexDoS result is an abstract
cost model, not a proof about Python's regex engine. V2 is a targeted benchmark
patch, not a claim that all inherited API weaknesses are removed; no V2 patch is
added for RegexDoS or JWT weak key.

## Reproduction

```bash
# All commands from the FormalWebAPI repository root:
python benchmarks/vampi/tools/prepare_vampi.py
lake build
lake env lean benchmarks/vampi/tools/check_property_boundary.lean
lake env lean benchmarks/vampi/tools/audit_vampi.lean
python -m unittest discover -s benchmarks/vampi/verification/tests -v
# Python 3.10 with benchmarks/vampi/tools/verification-requirements.txt installed:
python benchmarks/vampi/tools/verify_vampi.py --report benchmarks/vampi/results/reports/vampi_validation.json
```
