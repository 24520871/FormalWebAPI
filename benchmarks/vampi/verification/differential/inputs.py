"""Shared input format: one JSON object per line (JSONL), independent of the app's language.

    {
      "api": "vampi", "endpoint": "user_delete", "name": "fuzz-0007",
      "method": "DELETE", "path": "/users/v1/{}", "params": ["name1"],   # {} filled, URL-encoded, in order
      "auth": null | {"raw": "<header>"} | {"jwt": {...}, "scheme": "Bearer"},
      "body": <JSON>,                       # absent = no request body
      "fixture": {"<table>": [{"<column>": value, ...}, ...]},   # real DB column names
      "choices": [77, 85, 47]               # optional: values for the app's random draws
    }

`auth.jwt` holds claims relative to the time of the run ({"sub", "iat", "exp", "nbf"} as offsets in
seconds, "error", "key", "alg"), so a file stays valid however long after it was written.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_FILES = [HERE / "inputs/handwritten.jsonl", HERE / "inputs/fuzz.jsonl"]


def jwt_auth(sub="name1", *, key="random", alg="HS256", iat=-10, exp=3600, nbf=None, error=None,
             scheme="Bearer") -> dict:
    claims = {"sub": sub, "iat": iat, "exp": exp, "nbf": nbf, "error": error, "key": key, "alg": alg}
    return {"jwt": {k: v for k, v in claims.items() if v is not None}, "scheme": scheme}


def header(case: dict, now: int) -> str | None:
    """The Authorization header for this run."""
    import jwt
    auth = case.get("auth")
    if auth is None:
        return None
    if "raw" in auth:
        return auth["raw"]
    spec = auth["jwt"]
    claims = {k: now + spec[k] for k in ("iat", "exp", "nbf") if k in spec}
    claims.update({k: spec[k] for k in ("sub", "error") if k in spec})
    return f"{auth.get('scheme', 'Bearer')} {jwt.encode(claims, spec['key'], algorithm=spec['alg'])}"


def write(path: Path, cases: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(json.dumps(case, ensure_ascii=False, sort_keys=True) + "\n")


def load(paths: list[Path]) -> list[dict]:
    cases = []
    for path in paths:
        source = path.stem
        for line in path.read_text(encoding="utf-8").split("\n"):   # not splitlines: U+2028 etc. occur in strings
            if line.strip():
                case = json.loads(line)
                case["name"] = f"{source}:{case['name']}"
                cases.append(case)
    return cases
