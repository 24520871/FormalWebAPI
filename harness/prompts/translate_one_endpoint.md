Translate ONLY the endpoint identified in this task. Use the supplied Python handler, its dependencies,
OpenAPI slice, database schema, and actual Common declarations. Preserve the source behavior and bugs:
the order of validation and authentication, subjects used for lookup, status and body on every branch,
and all persistent state changes. Do not infer missing behavior from a different endpoint.

Write a total Lean 4.15 implementation with no sorry, admit, axioms, partial, unsafe, stubs,
undefined helpers, or placeholder branches. Respect the exact handler name and signature
specified in the task. Use only real Common declarations. Preserve all unrelated state.

Return ONLY one complete ```lean block containing the ENTIRE `def` declaration
(name, type and implementation) for this endpoint.
Do NOT include import, namespace, or end: the harness supplies those to form a complete Impl.lean.
The harness compiles Impl.lean with `lake env lean`. When it returns errors, use the first error
to revise the entire declaration; never append a second definition or repeat unchanged code.
Continue for the configured number of repairs. Do not claim semantic verification from
compilation alone: independent comparison with the real API requires oracle records.
