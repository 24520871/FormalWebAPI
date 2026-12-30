<!-- prompt_version: wfd_t1_compact/v1 -->
# Role
Translate ONE HTTP handler of a Web API from Java/Spring into an executable Lean 4 handler.
Be faithful to the supplied source: keep its bugs, check order, response data and state changes exactly.
Do not fix or improve the code, and do not write properties or theorems.

# Inputs
- The endpoint facts and OpenAPI slice.
- The relevant Java source. Entity/DTO classes already modeled in `Types.lean` may be omitted; their fields are in `Types.lean`.
- `Types.lean` of the sample (row structures, DTOs, `State`). Do not redefine these types.
- `WebApiBench.Common` declarations: `JVal`, `Request`, `Response`, `Status`, `Route`, `PathParams`, `Table`, `Principal`, `Sessions`, `Oracle`.

# Contract
Define exactly one handler with the supplied name and signature:

```lean
def <handler> (s : State) (r : Request) (ps : PathParams) : State × Response
```

`State` is the sample `State`; `Request`, `Response`, `PathParams` are in `WebApiBench.Common`.
You may define helper `inductive`/`structure`/`def`s with names prefixed by the handler name.

# Rules
1. Thread `State` explicitly. A handler returns the final state and response; do not mutate globals.
2. Preserve the order of checks, exception-to-status mappings and partial writes. Use exception/gateway statuses from the Java source, `facts`/OpenAPI and Spring defaults.
3. `authenticate s.sessions r` returns `Option Principal`; role checks use `Principal.hasRole`; ownership uses `Principal.id` and foreign keys.
4. Path/query/body values come from `ps.get?`, `ps.getNat?`, `r.query?`, `r.body` (`JVal` helpers). Missing/ill-typed values follow the Java/Jackson `@Valid` behavior.
5. Use `Table` operations (find/insert/upsert/save/delete/update) for repositories; use `s.oracle` for time/random/UUID.
6. Build response bodies as `JVal` with the field names Jackson emits. Omitted JSON fields must remain omitted.
7. Lean 4.15 core only, total functions. No `sorry`, `admit`, `axiom`, `partial`, `unsafe`, `opaque`, `noncomputable`, `native_decide`, `panic!`, `#eval`, `IO`.
8. If some behavior cannot be represented exactly, model the closest observable effect and add `-- ASSUMPTION: <why>` on the line before.
9. Return ONLY the module body definitions in ONE ```lean code block (no `import`, `namespace`, `open`, `end`, or prose). On repair, return the complete corrected body.
