# VAmPI ground-truth modeling contract

## Source and observation level

- Upstream commit: `f16052dce83f05847133ec98f01c5193a41de7d8`.
- Configuration: `vulnerable=1`, `tokentimetolive=60`, HS256 key `random`.
- Shared root Lean toolchain: `leanprover/lean4:v4.15.0`, core/Std/Lean only;
  no external Lean packages or per-API Lake configuration.
- Model: parsed-request Python **handlers + committed persistent database state**.
- A handler returns `ApiResponse × State`. State is never an HTTP response body.
- JSON serialization whitespace/key order is normalized, but the unsafe raw string
  construction in `error_message_helper` and SQL response is retained as `raw`.
- `ApiResponse.onWire` removes 204 bodies, matching Flask/Werkzeug. The handler
  result still records the body the Python controller constructed.

The OpenAPI slice is unchanged. When it disagrees with implementation, V1 follows
the implementation and the discrepancy is documented here. This is not a claim
that every OpenAPI security description is enforced by V1.

## Semantic boundaries and domain

`Environment` is an explicit input to the state-transition system, not a set of
axioms or an assumption of security. It supplies library observations:

| Boundary | Input / result | Responsibility |
|---|---|---|
| JWT parse/signature | raw bytes -> decoded token/invalid | Actual cryptographic codec; token `algorithm`, key, iat, nbf and exp checks remain explicit in Lean |
| JWT encode | token -> encoded bytes or exception | Raw signatures are abstracted, not replaced by a session store |
| Python regex | email -> match/no-match | Must use the exact regex at `users.py:145`; absent observation returns `external` |
| SQLite raw SQL | complete interpolated query -> row/no-row/exception | Must execute the unsafe query, not a sanitized lookup |
| JSON Schema diagnostics | schema/body -> exact error message | Validity is computed in Lean for the four source schemas; only diagnostic prose is external |
| SQLite value binding | parsed JSON value -> stored string/exception | Required for unvalidated password updates and pre-validation registration lookup |
| Commit | operation -> successful/failed commit | Persistent state changes only after commit; pending ORM objects are not persistent state |
| Population | three randrange(100) draws | Explicit choices; collisions preserve earlier individual commits |

`none` for a partial observation is **not** mapped to an HTTP denial. It produces
`ApiResponse.external`, whose `status` is `none`, and is not counted as a successful
or completed HTTP execution. Thus unknown regex/SQL/encode results do not silently
repair V1. Concrete adapters must agree with the library to establish refinement.
The finite `fixtureEnvironment` is executable evidence for named cases, not a
complete implementation of Python regex, SQLite, or cryptography. Its JWT strings
are symbolic byte names; unmapped symbolic names denote invalid tokens. Encode
and decode agree on the named login tokens. Source replay uses real signed JWTs.

Domain restrictions:

- Inputs are parsed standard JSON. Objects are canonical Python dictionaries
  (unique keys after JSON parsing). Decimal values use coefficient/exponent;
  non-standard NaN/Infinity, malformed HTTP framing and `get_json` transport
  exceptions are outside this layer. JSON `null` is inside the layer.
- Requests are evaluated sequentially against a stable snapshot; no concurrent
  commits between the two SQL lookups in `get_by_username`.
- Usernames and JWT `sub`, when present, are strings in the claim abstraction.
  Missing `sub` is modeled and can still authorize V1 book/password access.
  Ill-typed registered JWT claims and non-string `error` payloads require a richer
  codec/claim abstraction and are outside this benchmark domain.
- Claim numeric parsing is the codec boundary. Time is an explicit integer
  snapshot, not an assumed eternal token. Signature, iat/nbf and expiry errors are
  preserved. `errorClaim` models a string error returned in a decoded payload.
- Authentication means token acceptance, **not** proof of a real human's identity.
  An attacker knowing `random` can sign a token naming an existing account.
- `WellFormed` records the DB uniqueness and next-key conditions. Reachable DB
  states have positive SQLite row IDs below signed-64-bit exhaustion. Mutators
  need not implement SQLite's random row-ID fallback at that exhaustion boundary.
- SQLite's default foreign-key enforcement is off, as in the supplied config.
  Bulk deletion leaves books untouched; orphan reads can raise 500. No cascade
  is added. INTEGER PRIMARY KEY can reuse a deleted maximum ID: SQLAlchemy's
  `autoincrement=True` does not request SQLite's special AUTOINCREMENT table mode.
- Uncaught Python/ORM errors are represented by 500, without deployment-specific
  HTML or stack traces. Rollback/session cleanup is observed at the persistent
  state boundary. DDL drop/create success is assumed for `/createdb`; individual
  registration commits and title collisions are modeled.
- `initState` is the successful `[77,85,47]` population fixture. `handlePopulate`
  uses `initialBookChoices` and models partial population after a collision.

Runtime cost is outside the untimed state model: V1 retains its vulnerable regex
boundary and exact source. `V1_Vulnerable/RegexDos.lean` adds an abstract
backtracking cost model for the local part (`2^n` partitions), but this is not a
proof about Python's regex engine or an end-to-end ReDoS time bound. No rate
limiting is introduced into V1. Other claims about availability require a
resource/timed extension.

`V1_Vulnerable/JwtWeakKey.lean` models an attacker-created HS256 token when the
key `random` is known; `Properties/AdditionalVulnerabilities.lean` shows that a
forged admin token can delete another account through the existing V1 handler.
These are V1 vulnerability witnesses only; no V2 patch is added for RegexDoS or
JWT weak key.

## Source fidelity and OWASP mapping

| Operation | Source behavior kept in V1 | Category / interpretation |
|---|---|---|
| Register | Duplicate lookup before validation; HTTP 200 on duplicate; extra `admin` uses Python truthiness; no default book | API3:2023 property-level authorization / mass assignment |
| Login | Plaintext comparison; distinct 200 failure messages; stateless username-subject JWT | API2:2023 enumeration and weak signing key |
| Get user | Public, directly interpolated SQL, manually formatted JSON | SQL injection; not forced into a nonexistent API8:2023 injection category |
| Update email | Schema before auth; ignores URL username; changes token owner's email; vulnerable regex; 204 | API4:2023 resource-consumption concern, **not cross-user mutation BOLA** |
| Update password | Auth before body inspection; truthy unvalidated password; URL target, no ownership check | API1:2023 BOLA |
| Delete user | Looks up token user and checks DB `admin`; 401 for non-admin | Local admin-only property holds, but registration can grant admin |
| Debug | Public plaintext passwords and admin flags | API3:2023 exposure; API8:2023 exposed debug surface |
| Get book | Any accepted JWT can retrieve another owner's secret, even absent/stale sub | API1:2023 BOLA |
| Add book | Owner-scoped duplicate check, globally unique title at commit | Another owner's duplicate causes 500, not the controller's 400 |
| List books | Public title/owner; orphan owner dereference can fail | Source behavior, not secret disclosure |
| Createdb | Public destructive reset; separately committed initialization | API8:2023 exposed administration surface |

OpenAPI discrepancies include login failure examples/statuses, absent required
JSON fields in OpenAPI versus controller schemas, and an array response schema
for get-book versus the controller's single object. The benchmark preserves both
artifacts instead of rewriting upstream evidence.

## Benchmark-designed V2 (not an upstream release)

- Registration accepts the same source fields but always creates a member.
- Password update requires accepted `sub = URL username` before delegation.
- Email requires explicit path ownership and a linear ASCII validation policy;
  this is an intentional contract change, not regex-language equivalence.
- Book detail uses owner-scoped lookup, returning 404 for inaccessible titles.
- Public debug becomes the public username/email projection.
- Delete remains admin-only, with the same 401 policy as upstream.

These are targeted patches. Enumeration, weak JWT signing configuration, raw SQL
and unauthenticated database reset are residual weaknesses in the inherited API;
the project does not label the entire service secure. Owner theorems bind to JWT
subject, not to an independent unforgeable principal. No theorem assumes the weak
key is secret. Registration patch blocks the demonstrated self-promotion trace;
it does not claim to block a forged admin token.

## Properties and evidence

`Invariants.lean` defines handler-parametric policies and imports only
`Common.Views` (transitively Common.State/Security/Basic). Response projections
are version-neutral data formatting functions. It does not load V1/V2 handlers,
fixtures or reference proofs. V1 projection names remain definitionally equal
aliases so model outputs and policy meaning are preserved.

`Properties/Proofs.lean` explicitly imports the concrete V1/V2 models;
`Validation.lean` explicitly imports V1. `tools/check_property_boundary.lean`
checks the actual imported module/constant environment of the property input.
The full `VampiFormal` root still loads ground truth for the evaluator: candidate
workspace isolation and an import allowlist remain a separate evaluation step.

| Policy | V1 | V2 / evidence in `Properties/Proofs.lean` |
|---|---|---|
| PasswordOwnerOnly | False | `patchedPasswordOwnerOnly`; concrete attack and negation theorem |
| PasswordFrame | True | Both versions proven; authorized positive example |
| EmailIsolation | True | Both versions proven |
| EmailPathOwnerOnly | False (not mutation BOLA) | `patchedEmailPathOwnerOnly`; mismatch + authorized examples |
| DeleteAdminOnly / DeleteFrame | True locally | Both versions proven; escalation trace distinguishes local from multi-step policy |
| RegisterNoAdmin | False | `patchedRegisterNoAdmin`; boolean and non-boolean admin witnesses |
| BookOwnerOnly | False | `patchedBookOwnerOnly`; cross-owner secret witness and authorized positive case |
| BookReadOnly | True | Both versions proven |
| DebugPublicOnly | False | `patchedDebugPublicOnly`; explicit password exposure and negation |

Frames constrain the entire post-state, not just the HTTP status. `setEmail` and
`setPassword` preserve every other field and every non-target user. Positive
examples prevent a reject-all patch from being accepted as the intended repair.

## Reproduce verification

Run from the **FormalWebAPI repository root**, using its shared Lake workspace:

```bash
lake build
lake env lean benchmarks/vampi/tools/check_property_boundary.lean
lake env lean benchmarks/vampi/tools/audit_vampi.lean

# In an isolated Python 3.10 environment:
python -m pip install -r benchmarks/vampi/tools/verification-requirements.txt
python benchmarks/vampi/tools/verify_vampi.py
```

The replay imports original controllers/models unchanged with an in-memory
SQLite database and a minimal Flask/config bootstrap. It compares Lean and Python
status, normalized wire body, and full committed users/books for each named case.
It uses upstream dependency pins; Werkzeug is pinned for Flask 2.2 compatibility.
Connexion's OpenAPI routing/validation is outside this handler-level comparison.
The replay is regression/refinement evidence on finite cases, not a universal
proof of equivalence between Python and Lean.

The Lean 4.15 port replaces the single-character `String.splitOn` operations
with `splitOnChar`, a structural implementation retaining empty fields and
Unicode characters. This preserves Python's explicit-space header behavior and
V2's delimiter policy while allowing concrete kernel proofs to reduce. Thirteen
header and seven delimiter edge cases are additionally compared against Python.
The 43 original handler cases and all property statements/proofs remain in place.
Current audit baseline after the RegexDoS/JWT translations: 696 kernel-safe
declarations / 175 theorem declarations. The earlier property-separation
baseline was 681/170; the 4.8 baseline (649/162) is superseded.
Compiler-generated declarations account for part of the change, not newly assumed
security facts.

`tools/prepare_vampi.py` regenerates source slices, schema, metadata and the
benchmark-designed OpenAPI delta. Ground-truth solution references are evaluator
metadata; only each task's `inputs` and requirements should be sent to an LLM.
Task artifact paths are relative to `path_base` (`benchmarks/vampi`); the compile
working directory is the workspace root. Scripts resolve root independently of
the caller's current directory and metadata reads the root toolchain.
Compilation alone is insufficient: preserve the named declarations/properties,
reject forbidden proof escapes, inspect theorem dependencies, check source
fidelity, and retain the listed positive behavioral examples.

The audit traverses every kernel-safe loaded `VampiFormal` declaration and permits only the
standard Lean axioms `propext`, `Classical.choice`, and `Quot.sound`. Any project
axiom or dependency on `sorryAx`/native-reduction trust escapes fails the command.
Unsafe compiler-generated IR is excluded; it is not a kernel proof dependency.
Some proofs use standard classical reasoning through core tactics; no claim of
axiom-free intuitionistic proofs is made.
