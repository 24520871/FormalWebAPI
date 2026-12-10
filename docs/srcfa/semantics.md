# Supported SRCFA semantics and assurance

M2–M4 execute original Python and generated Lean independently for a closed
subset. Unsupported source stops before execution. Unsupported candidate syntax
is policy-rejected and can receive repair feedback.

| Surface | Supported behavior |
|---|---|
| Types | Exact Python int/bool/str paired with Lean Int/Bool/String |
| Integers | Canonical signed decimal strings, arbitrary precision within recorded protocol/resource bounds |
| Booleans | Distinct from integers, without coercion between true and 1 |
| Strings | Exact Unicode scalar sequences, empty/control characters, identity and equality, no normalization |
| Python expressions | Parameters/constants, signed unary arithmetic, integer + - *, same-type comparisons, Boolean not/and/or on Boolean operands |
| Python control flow | Return and multiline if/else with Boolean guards; conservative per-function branch arcs |
| Lean expressions | Fixed argN, literals, parentheses, !, unary -, + - *, == != < <= > >=, && and ||, if/then/else, decide |
| Containers | Recursive protocol codecs exist; task interfaces reject containers until runtime adapters exist |
| Unsupported | Imports/calls, decorators/defaults, dynamic annotations, locals/mutation, loops, recursion, exceptions, division/modulo, implicit truthiness, mixed-type comparison, string ordering and API effects |

Type hints do not enforce the input domain. The independently declared task
domain and exact codecs validate arguments before execution. Generated and
shrunk inputs retain the domain. Original bytes compile unchanged inside the
reference worker; source is never imported on the host. Source bugs are preserved.

The expression AST emits a fixed definition under SRCFA.Generated, importing
only Init. Declarations, imports, macros, tactics, options, axioms, placeholders,
unsafe code, IO, FFI and arbitrary names are outside the candidate grammar.
A trusted frontend additionally elaborates the implementation, audits its safe
dependency closure and restricts added declarations to its namespace.

The pinned Lean compiler generates unsafe _cstageN and nested
_closed_N._cstageN implementation artifacts; those exact compiler-generated
name forms are allowed. The candidate declaration itself must remain safe.
The separately compiled trusted runner imports core Json support and checks the
fixed interface. Compilation alone never grants acceptance.

Typed_unbounded describes the mathematical domain. Protocol limits remain
separate: 4096 characters per encoded integer, 1 MiB per host document/combined
source, 32 source files/arguments, and declared input/output limits up to 1 MiB.
Committed tasks use 16-KiB frames. The expression parser also bounds token count,
nesting and literal digits. Exceeding a limit is explicit failure or unresolved
evidence, without silently narrowing the source domain.

Original Python statement-arc coverage uses isolated tracing with stable
source-digest/path/span IDs and a fixed denominator. Short-circuit internals are
not separate statement arcs. Boolean input combinations, integer signs/magnitude
and comparison boundaries have separate differential-test obligations.
SATISFIED_ON_TESTS, VIOLATED, UNTESTED, UNKNOWN and UNSUPPORTED remain distinct;
none is a proof claim. Unreachable required arcs are not silently excluded.

Reference outcomes enter the cache only after equal fresh-process replays.
Cached outcomes are periodically replayed; mismatches are replayed on both
runtimes. Nondeterminism, exceptions outside the contract, malformed output,
timeout, crash, resource limits and infrastructure errors remain unresolved.
Unresolved-source receipts persist separately from successful cache entries and
remain authoritative across case renaming, candidate rechecks and continuation.
Two failed executions cannot match. Exact tagged values preserve strings and
the integer/Boolean distinction.

DEV_PASS requires compilation/interface/audit pass, complete semantic matches,
coverage threshold and required obligations. ACCEPTED_EMPIRICAL additionally
requires the configured adaptive search and final immutable freeze checks.
Finite Boolean spaces may exhaust adaptive generation; exact cardinality and
case counts are recorded without granting bounded-equivalence assurance.
A non-finite generator failing to fill its budget cannot pass.

Held-out evaluation, SMT and source-linked equivalence proofs are not performed.
Formal status remains NOT_RUN until the separate M5 phase is implemented.
