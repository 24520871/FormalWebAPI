# Java → Lean transpiler

This experimental track replaces LLM steps P3/P4 for a subset of Spring MVC. It reads Java sources and the shared P2/P5 contract. It never reads LLM candidates, hidden.json, specs or test outputs. Generation uses only Python's standard library and the JDK compiler API.

## Run from the repository root

Use Python 3.10+, a full JDK 17+ with `java` on PATH, and the Lean version in `lean-toolchain`. The runner also detects the repository's `.tools/elan` installation when Lake is absent from PATH.

```bash
python3 pipeline/scripts/transpile.py --raw http-patch-spring --raw spring-rest-example --save-ast
python3 -m unittest discover -s pipeline/tests -p test_transpile.py -v
```

Each invocation creates a fresh directory below `pipeline/out/transpiler/`. The CLI prints its report path. Use `--out DIR` to change the parent directory. No shared Lean or raw files are changed. A sample needs Java under `raw/<sample>/source`, the P1 facts, P2 types, P5 router, OpenAPI and the corresponding generated Types.lean.

- `report.json` contains source and facts hashes, JDK version, frontend diagnostics, timing, assumptions, handler coverage, rejection reasons and the operations emitted for each generated handler.
- `ast.json` is optional with `--save-ast`. It describes the syntax consumed by the rules, with declaring owners and method signatures where javac found them.
- `WebApiBench/<ApiId>/Impl/{Handlers,Router}.lean` implements the supported subset under the shared `Impl.step` signature. Only generated routes are included in the workspace copy of `raw/<sample>/router.json`. The original contract determines the coverage denominator. Never score a fallback 404/405 from this partial router on a declined route.
- `raw/<sample>/check.json` records the P6 build, lexical checks, axiom audit and smoke probes. Use `--no-check` to skip P6. A sample with no translated handler gets a report only. P6 never runs on a synthetic stub.

The default exit status is zero if every requested sample generated at least one handler and all requested checks passed. Add `--require-all` to fail for any unsupported handler. Repeat `--raw` to survey multiple samples.

## How translation works

The P5 contract selects a Java method by file, name and source position. The compiler does not dispatch on the sample, URL or handler name. A new controller needs a P2/P5 contract, but can reuse the rules below without a new handler template.

1. [Frontend.java](Frontend.java) records statements, expressions, annotation arguments and declared types before javac inserts synthetic methods. It then attaches resolved methods and primitive equality information. Syntax errors stop translation. Missing external dependencies are common in the supplied slices. Use `--classpath` for compiled dependencies. Annotation processing stays disabled. Reported call counts refer to visited invocation nodes across source files and include non-handler code.
2. [lower.py](lower.py) lowers a method into a tree of parameter bindings, lets, option matches, branches, effects and exits. The compiler carries an environment mapping each Java name to a typed term. Assignment gives a local a fresh name. Both arms of an if inherit the remainder of the method, but a return or throw stops that path. A size limit bounds branch expansion. The same sequencing handles pure helper methods. Unsupported instructions reject the handler, including those found in a branch.
3. [expressions.py](expressions.py) translates literals, non-null scalar locals, fixed-width addition, subtraction, multiplication, selected comparisons, Boolean operators, conditional expressions and selected string/list calls. Java string length counts UTF-16 units. Some IR terms contain Lean expressions. This IR is intended for code generation and inspection, not an independent semantics of Java.
4. [spring.py](spring.py) handles MVC request bindings, status and exception responses, a restricted SQL query grammar and JavaBean projections. [bindings.py](bindings.py) resolves dependencies and validates supported service and MapStruct contracts. The supported service adapters include a list read, Optional lookup by key and removal by key equality. A Spring Data native `SELECT * FROM table WHERE column=?1` can target a P2 String field or join column. An inverse OneToMany property is derived by filtering the related table. Custom converters, queries and services still need additional rules.
5. [emit.py](emit.py) prints the control-flow tree and encoders into Lean. [Runtime.lean](Runtime.lean) supplies range checks, parsing, dates and UTF-16 operations. P5 renders the subset router. [check.py](../scripts/check.py) runs in a subprocess with `--workspace` pointing to the generated project.

The implementation adapts a subset of leanfran's MethodModel and Autoform's UTF-16 implementation for Lean 4.15. [Third-party source and changes](third_party/README.md) records commits, adaptations and license terms. The upstream projects' full compilers and verification results are not part of this track.

## Empirical scope

| P5 sample | Generated | Current boundaries |
|---|---:|---|
| http-patch-spring | 3/7 | List, read by ID, delete. Complex body decoding and JSON Patch remain unsupported. |
| spring-rest-example | 2/9 | Project and problem reads with guards, repository queries, serialization and exception advice. JPA writes, transactions and try/catch remain unsupported. |
| blogapi-AlbumController | 0/5 | Authorization, user injection and application-defined pagination defaults remain unsupported. |

The denominator includes all registered handlers. These are generation counts. Passing P6 only establishes the mechanical checks and smoke results. In particular, the empty problem collection case returns HTTP 501 through the Java exception advice. Its nonempty case returns 200. The compiler does not generate placeholder handlers.

The supported domain assumes JSON, a single injectable service implementation, non-null scalar bindings and lists, representable P2 fields, exact String column equality and successful reads. ORM iteration uses table order. UTC timestamps use millisecond precision in years 1970–9999 and the fixed Oracle clock. Lombok and same-name MapStruct mappings use modeled getters and Jackson NON_NULL. Advice errors use a modeled Date, exception message and request URI. Other errors default to an empty body. CORS, container errors, arbitrary filters, content negotiation, reference identity, general exception flow, loops and concurrency are outside this model. A generated candidate can still be semantically wrong. Runs record these assumptions and partial javac attribution in report.json.

## Validation

- [Python tests](../tests/test_transpile.py) exercise determinism, source mutations, unsupported operations and an unrelated checkout controller with GET/POST, query defaults, scalar JSON body, branching, local reassignment, a helper and integer overflow. That controller is a test fixture, excluded from the coverage counts.
- [Contact tests](../tests/TranspiledContacts.lean) include 16 assertions and two Lean proofs of state preservation for generated GET handlers. A JVM test uses the original DefaultContactService with a minimal Contact class and stand-in Spring annotation. It compares lookup IDs and remaining IDs after each delete.
- [Spring tests](../tests/TranspiledSpring.lean) check query filtering, nested relationships, empty results, errors and UTF-16 lengths. They use explicit expected values. Full HTTP differential testing and proof of Java-to-Lean equivalence remain open.
