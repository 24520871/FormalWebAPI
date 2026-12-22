# Task: generate test inputs for the VAmPI API

You are given a vulnerable-on-purpose Flask API (VAmPI) and a few tools. Write a **seeded, reproducible
generator** of HTTP test inputs for its 14 endpoints. The inputs will be used later for differential
testing: each input is run on the real app and on independent re-implementations of every endpoint,
and every difference in HTTP status, `Content-Type`, response body or database afterwards is reported. You will not see
those re-implementations, and you should not try to guess how they are written: aim at the real app's
behaviour, all of it.

## What is in this archive

| Path | Content |
|---|---|
| `benchmarks/vampi/data/raw/vampi/VAmPI/` | The app (source, `openapi_specs/openapi3.yml`, pinned `requirements.txt`) |
| `benchmarks/vampi/data/processed/vampi/manifest.json` | The 14 endpoints: method, path template, view function, source lines |
| `benchmarks/vampi/data/processed/vampi/endpoints/<endpoint>/` | Per endpoint: handler source, OpenAPI slice, provenance |
| `benchmarks/vampi/data/processed/vampi/schema/schema.json` | Database schema (tables `users`, `books`) |
| `benchmarks/vampi/verification/differential/inputs.py` | **The input format** (read its docstring) and helpers (`jwt_auth`, `write`, `freeze`) |
| `.../differential/oracle.py` | Runs one input on the real app: loads the fixture into SQLite, sends the request, dumps the DB |
| `.../differential/routes.py` | Maps `method` + `path` to an endpoint (from `manifest.json`) |
| `.../differential/coverage_check.py` | Runs input files on the real app; per endpoint: how many reached the view, and line/branch coverage of the view and the app functions it calls |
| `.../differential/scope.py` | Which app functions belong to an endpoint (used by `coverage_check.py`) |
| `.../differential/requirements.txt` | Pinned environment (Python 3.11) |

## Facts about the setup

- The app runs with `vulnerable=1`, `tokentimetolive=60`, JWT secret `random` (see `config.py`).
  Branches under `if vuln: ... else:` are unreachable; `coverage_check.py` leaves them out.
- Each input brings its **own whole database** (`fixture`, rows by real column names). It must be
  loadable: NOT NULL and UNIQUE constraints hold; SQLite does not enforce foreign keys.
- The app draws `randrange(100)` when it creates users (`/createdb`, registration). `choices` in an input
  fixes those draws, in order.
- connexion (the framework) validates requests against the OpenAPI spec and may answer before the view
  runs. Such inputs are fine but are not scored; make sure each endpoint still gets many inputs that reach
  the view.
- **Coverage is necessary, not sufficient.** It does not see exceptions raised inside expressions (e.g. an
  attribute of a missing row) or differences that come only from data. Reason about every way each view
  and the model functions it calls can behave: each response, each uncaught exception (HTTP 500), each
  database effect, including partial writes.

## Generation rules

1. **Build joint conditions on purpose.** Drawing every field independently almost never makes several
   conditions hold together. For each endpoint, reserve a share of the inputs for its complete success path,
   taking the values from the fixture: e.g. a login with the username *and* password of an existing user; a
   valid token of an existing *admin* deleting an existing user, and a missing one; a valid token with a valid
   e-mail address; an existing book whose owner exists.
2. **Then break one condition at a time** (wrong password, expired token, actor deleted, orphan book, duplicate
   title, missing field, ...), and keep a share of fully random inputs for what you did not think of.
3. **Every outcome of a view gets at least 5 inputs** that reach it. An outcome is a distinct `return`
   statement or an uncaught exception (HTTP 500), seen on the real app, not assumed from the generator.
4. **Coverage gate:** in `coverage_check.py`, every reachable line and branch is taken, per endpoint, in the view
   and in the app functions it calls. The `else` side of `if vuln` is already left out. Explain any other gap in
   the notes with the reason that endpoint cannot reach it (e.g. connexion rejects the request first).
5. **Few wasted inputs:** keep those answered by connexion under about 10% per endpoint.
6. **No duplicates:** no two inputs of an endpoint are equal apart from `name`.
7. `generate.py` takes `--seed` and `--out`, so another, separate set can be made without editing it.

## Deliverables

1. `benchmarks/vampi/verification/differential/generate.py`: a generator with a fixed seed, built on a
   pinned library (Hypothesis is installed in the pinned environment; something else is fine if pinned).
   Same seed and versions give the same file, byte for byte.
2. `benchmarks/vampi/verification/differential/inputs/frozen/*.jsonl`: its output, in the `inputs.py`
   format. Roughly 100 to 200 inputs per endpoint that reach the view, at most about 3000 in total.
   Then run `python inputs.py freeze inputs/frozen` to write `MANIFEST.json` (sha256 of each file).
3. `benchmarks/vampi/verification/differential/GENERATOR_NOTES.md`: for each endpoint, the behaviours
   you targeted, how the generator reaches them and how many inputs reach each outcome (rule 3); the `coverage_check.py` output; known gaps.

## Running

```
py -3.11 -m venv .venv
.venv/Scripts/python -m pip install -r benchmarks/vampi/verification/differential/requirements.txt
cd benchmarks/vampi/verification/differential
python generate.py
python coverage_check.py inputs/frozen/*.jsonl
python inputs.py freeze inputs/frozen
```

If your environment cannot install packages, still write the generator and notes; the coverage run
will be done afterwards.
