# PastaLean T1 feasibility probe (not a dataset generator)

Reproduce using an external, pinned checkout. Do **not** add PastaLean as a
dependency of this repository's Lean 4.15.0 Lake project:

```bash
git clone --depth 1 https://github.com/siddhartha-gadgil/PastaLean.git /tmp/opencode/pastalean-feasibility
git -C /tmp/opencode/pastalean-feasibility rev-parse HEAD
python -m harness.experiments.pastalean_probe --checkout /tmp/opencode/pastalean-feasibility
```

The experiment used upstream commit `075405982ef40d8e2bf8bd96fbd0ad25add4940d`.
Check that commit before importing code from this third-party checkout. To
reproduce **exactly** after upstream moves, fetch and check out that commit
in the external checkout.

The probe calls PastaLean's real Python AST → JSON IR visitor on the **original
unmodified** VAmPI `update_email` handler. It checks whether the best-effort
frontend has replaced any statements by `pyUnsupported`, and extracts the
existing `responseObject` assignment into a separate, clearly incomplete
pure-fragment probe. A successful frontend/fragment result is **not** a valid
T1 implementation. No `Candidate.lean`, `Spec.lean`, or `Impl.lean` is emitted.

The full Lean backend cannot be tested in the current workspace as-is:
PastaLean pins Lean 4.36.0 plus Mathlib; this project pins Lean 4.15.0
without Mathlib. In particular `full_handler_faithful: false` means **do not**
offer that generated IR to a proof agent as a faithful implementation. Future
work needs a reviewed adapter for Flask, JSON schema, JWT, regex, and database
state, an isolated PastaLean build, then Python ↔ Lean differential tests
before any theorem/proof claims.
