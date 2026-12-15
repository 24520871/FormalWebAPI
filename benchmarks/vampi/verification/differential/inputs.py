"""Shared input format: one JSON object per line (JSONL), independent of the app's language.

    {
      "name": "0007",                       # unique within the file
      "method": "DELETE", "path": "/users/v1/{username}",   # path template exactly as in the OpenAPI spec
      "params": {"username": "name1"},      # one value per {param}, URL-encoded by the runner
      "auth": null | {"raw": "<header>"} | {"jwt": {...}, "scheme": "Bearer"},
      "body": <JSON>,                       # absent = no request body
      "fixture": {"<table>": [{"<column>": value, ...}, ...]},   # real DB column names
      "choices": [77, 85, 47]               # optional: values for the app's random draws
    }

`auth.jwt` holds claims relative to the time of the run ({"sub", "iat", "exp", "nbf"} as offsets in
seconds, "error", "key", "alg"), so a file stays valid however long after it was written.
The endpoint is derived from method + path (routes.py); an "endpoint" label, if present, must agree.

Freezing: `python inputs.py freeze <dir>` writes <dir>/MANIFEST.json with the sha256 of every *.jsonl
there. The runner refuses a file whose hash differs from its directory's MANIFEST.json.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FROZEN = HERE / "inputs/frozen"     # the scored set, written blind to any translation
DEV = HERE / "inputs/dev"           # written after seeing model outputs: for developing the verifier only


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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(directory: Path) -> Path:
    files = sorted(directory.glob("*.jsonl"))
    if not files:
        raise SystemExit(f"no *.jsonl in {directory}")
    manifest = directory / "MANIFEST.json"
    manifest.write_text(json.dumps({f.name: sha256(f) for f in files}, indent=1) + "\n", encoding="utf-8")
    return manifest


def check_frozen(path: Path) -> str | None:
    """sha256 if the file is listed in its directory's MANIFEST.json; error if listed with another hash."""
    manifest = path.parent / "MANIFEST.json"
    if not manifest.is_file():
        return None
    expected = json.loads(manifest.read_text(encoding="utf-8")).get(path.name)
    actual = sha256(path)
    if expected is None:
        raise SystemExit(f"{path.name} is not listed in {manifest}")
    if expected != actual:
        raise SystemExit(f"{path} changed after freezing (sha256 {actual}, manifest {expected})")
    return actual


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


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "freeze":
        print(freeze(Path(sys.argv[2])))
    else:
        raise SystemExit("usage: python inputs.py freeze <directory>")
