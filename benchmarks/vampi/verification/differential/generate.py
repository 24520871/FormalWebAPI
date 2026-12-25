"""Turn one model-written Hypothesis strategy into test inputs (inputs.py format). Seeded: same strategy, seed
and versions give the same file.

The strategy file defines `case(draw)` with @st.composite, for one endpoint; it returns
{"fixture", "params", "auth", "body", "choices"}. Method, path and names are added here. A case that breaks
the format or the database constraints is dropped and its reason counted; duplicates are dropped.

The strategy is untrusted code. harness.fuzzgen runs this file from a temporary directory that holds only
this file, inputs.py and the strategy, with no API key in the environment. Imports are limited to ALLOWED and
the names in BLOCKED are refused. That stops accidents, it is not a sandbox.

    python generate.py strategy.py --route route.json --out cases.jsonl [--seed 0] [--count 150]
"""
from __future__ import annotations

import argparse
import ast
import builtins
import json
import re
import sys
import traceback
from collections import Counter
from pathlib import Path

from inputs import jwt_auth, write

ALLOWED = {"hypothesis", "string", "json", "math"}
BLOCKED = {"open", "exec", "eval", "compile", "input", "globals", "locals", "vars", "getattr", "setattr", "delattr",
           "breakpoint", "help", "memoryview", "exit", "quit"}
TABLES = {"users": {"id": int, "username": str, "password": str, "email": str, "admin": bool},
          "books": {"id": int, "book_title": str, "secret_content": str, "user_id": int}}
UNIQUE = {"users": ("id", "username"), "books": ("id", "book_title")}
CLAIMS = {"sub": str, "error": str, "key": str, "alg": str, "iat": int, "exp": int, "nbf": int}
MAX_TEXT, MAX_ROWS = 200, 8


def is_a(value, kind: type) -> bool:
    return type(value) is kind      # bool is an int for isinstance


def check_text(value: str, where: str) -> None:
    if len(value) > MAX_TEXT:
        raise ValueError(f"{where}: string longer than {MAX_TEXT}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{where}: string is not valid UTF-8 (lone surrogate)") from None


def check_json(value, where: str) -> None:
    if is_a(value, str):
        check_text(value, where)
    elif is_a(value, list):
        for item in value:
            check_json(item, where)
    elif is_a(value, dict):
        for key, item in value.items():
            if not is_a(key, str):
                raise ValueError(f"{where}: object key is not a string")
            check_text(key, where)
            check_json(item, where)
    elif is_a(value, float):
        raise ValueError(f"{where}: floats are not supported, use integers")
    elif value is not None and type(value) not in (bool, int):
        raise ValueError(f"{where}: {type(value).__name__} is not a JSON value")


def check_header(value: str, where: str) -> None:
    check_text(value, where)
    if any((ord(c) < 32 and c != "\t") or ord(c) > 126 for c in value):
        raise ValueError(f"{where}: a header may only hold printable ASCII and tabs")


def check_auth(auth) -> None:
    if auth is None:
        return
    if is_a(auth, dict) and set(auth) == {"raw"} and is_a(auth["raw"], str):
        return check_header(auth["raw"], "auth.raw")
    if not (is_a(auth, dict) and set(auth) <= {"jwt", "scheme"} and is_a(auth.get("jwt"), dict)):
        raise ValueError("auth: must be None, {'raw': str} or the result of jwt_auth(...)")
    if not is_a(auth.get("scheme", "Bearer"), str):
        raise ValueError("auth: scheme must be a string")
    check_header(auth.get("scheme", "Bearer"), "auth.scheme")
    claims = auth["jwt"]
    for name, value in claims.items():
        if name not in CLAIMS or not is_a(value, CLAIMS[name]):
            raise ValueError(f"auth: claim {name!r} is unknown or has the wrong type")
        if is_a(value, str):
            check_text(value, f"auth claim {name}")
        elif not 10 <= abs(value) <= 10 ** 6:
            raise ValueError("auth: iat/exp/nbf are offsets in seconds, 10 to 1000000 away from now in either direction")
    if not claims.get("key") or claims.get("alg") not in ("HS256", "HS384", "HS512"):
        raise ValueError("auth: key must not be empty and alg must be HS256, HS384 or HS512")


def check_fixture(fixture) -> None:
    if not (is_a(fixture, dict) and set(fixture) == set(TABLES)):
        raise ValueError("fixture: must have exactly the tables users and books")
    for table, columns in TABLES.items():
        rows = fixture[table]
        if not is_a(rows, list) or len(rows) > MAX_ROWS:
            raise ValueError(f"fixture.{table}: must be a list of at most {MAX_ROWS} rows")
        for row in rows:
            if not (is_a(row, dict) and set(row) == set(columns)):
                raise ValueError(f"fixture.{table}: each row needs exactly the columns {', '.join(columns)}")
            for column, kind in columns.items():
                if column == "user_id" and row[column] is None:
                    continue
                if not is_a(row[column], kind):
                    raise ValueError(f"fixture.{table}.{column}: must be {kind.__name__}")
                if kind is str:
                    check_text(row[column], f"fixture.{table}.{column}")
                elif kind is int and not 1 <= row[column] <= 10 ** 6:
                    raise ValueError(f"fixture.{table}.{column}: must be 1 to 1000000")
        for column in UNIQUE[table]:
            if len({row[column] for row in rows}) < len(rows):
                raise ValueError(f"fixture.{table}.{column}: must be unique")


def check_case(raw, route: dict) -> dict:
    """The case in inputs.py format, or ValueError with a reason that names no value."""
    if not is_a(raw, dict):
        raise ValueError("case must return a dict")
    if unknown := set(raw) - {"fixture", "params", "auth", "body", "choices"}:
        raise ValueError(f"unknown keys: {sorted(map(str, unknown))}")
    check_fixture(raw.get("fixture"))
    params, wanted = raw.get("params") or {}, re.findall(r"\{(\w+)\}", route["path"])
    if not is_a(params, dict) or sorted(params) != sorted(wanted) or not all(is_a(v, str) for v in params.values()):
        raise ValueError(f"params: must hold exactly {wanted}, as strings")
    for value in params.values():
        check_text(value, "params")
    case = {"endpoint": route["endpoint"], "method": route["method"], "path": route["path"], "params": params,
            "fixture": raw["fixture"]}
    check_auth(raw.get("auth"))
    if raw.get("auth") is not None:
        case["auth"] = raw["auth"]
    if "body" in raw:
        if route["method"] not in ("POST", "PUT"):
            raise ValueError(f"body: {route['method']} sends no body here, leave the key out")
        check_json(raw["body"], "body")
        case["body"] = raw["body"]
    if route["endpoint"] == "database_populate":
        choices = raw.get("choices")
        if not (is_a(choices, list) and len(choices) == 3 and all(is_a(c, int) and 0 <= c < 100 for c in choices)):
            raise ValueError("choices: must be a list of three integers from 0 to 99")
        case["choices"] = choices
    elif raw.get("choices") is not None:
        raise ValueError("choices: only for database_populate, leave the key out")
    return case


def load_strategy(code: str):
    tree = ast.parse(code, "<strategy>")
    for node in ast.walk(tree):
        modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
            [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        for module in modules:
            if module.split(".")[0] not in ALLOWED:
                raise ValueError(f"import of {module} is not allowed; allowed: {', '.join(sorted(ALLOWED))}")
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
        if name in BLOCKED or (name.startswith("__") and name.endswith("__")):
            raise ValueError(f"use of {name} is not allowed")

    def limited_import(name, *args, **kwargs):
        if name.split(".")[0] not in ALLOWED:
            raise ImportError(f"import of {name} is not allowed")
        return __import__(name, *args, **kwargs)

    from hypothesis import strategies as st
    safe = {k: v for k, v in vars(builtins).items() if k not in BLOCKED}
    names = {"__name__": "strategy", "__builtins__": {**safe, "__import__": limited_import}, "st": st, "jwt_auth": jwt_auth}
    exec(compile(tree, "<strategy>", "exec"), names)
    if not callable(names.get("case")):
        raise ValueError("the code must define `case` with @st.composite")
    return names["case"]()


def collect(strategy, route: dict, count: int, seed_value: int) -> tuple[list[dict], dict]:
    from hypothesis import HealthCheck, Phase, given, seed, settings
    found, dropped, drawn = {}, Counter(), 0

    @seed(seed_value)
    @settings(max_examples=count, database=None, deadline=None, phases=[Phase.generate],
              suppress_health_check=list(HealthCheck))
    @given(strategy)
    def record(raw):
        nonlocal drawn
        drawn += 1
        try:
            case = check_case(raw, route)
        except ValueError as error:
            dropped[str(error)] += 1
            return
        key = json.dumps(case, sort_keys=True, ensure_ascii=False)
        if key in found:
            dropped["duplicate of an earlier case"] += 1
        found.setdefault(key, case)

    record()
    cases = [{**case, "name": f"{route['endpoint']}/{index:04d}"} for index, case in enumerate(found.values())]
    return cases, {"drawn": drawn, "kept": len(cases), "dropped": dict(dropped.most_common(8))}


def describe_error(error: BaseException) -> str:
    """Message plus the strategy's own lines: no path of this machine."""
    lines = [f"  line {f.lineno}, in {f.name}" for f in traceback.extract_tb(error.__traceback__) if f.filename == "<strategy>"]
    if isinstance(error, SyntaxError):
        lines.append(f"  line {error.lineno}")
        return f"SyntaxError: {error.msg}\n" + "\n".join(lines)
    return f"{type(error).__name__}: {str(error)[:600]}\n" + "\n".join(lines[-5:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("strategy", type=Path)
    parser.add_argument("--route", type=Path, required=True, help="JSON: endpoint, method, path")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--count", type=int, default=150)
    args = parser.parse_args()
    route = json.loads(args.route.read_text(encoding="utf-8"))
    code = args.strategy.read_text(encoding="utf-8")
    try:
        cases, summary = collect(load_strategy(code), route, args.count, args.seed)
    except Exception as error:      # anything the model's code raises is feedback, not a crash of this tool
        print(json.dumps({"error": describe_error(error)}))
        return 1
    write(args.out, cases)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
