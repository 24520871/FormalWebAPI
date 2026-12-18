"""Single source for "HTTP route <-> Python view <-> Lean entry point"; nothing here is written by hand
except how the six request types of Common/Basic.lean are filled from an HTTP request.

- method, path template, Python view function: data/processed/vampi/manifest.json
- Lean declaration and signature: the T1 task files (the same ones harness.translate uses, and whose
  interface it type-checks on every translation)
"""
from __future__ import annotations

import json
import re
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MANIFEST = ROOT / "benchmarks/vampi/data/processed/vampi/manifest.json"

# Lean request type -> (path parameter feeding each String field, has authorization, has body).
# From Common/Basic.lean; the only hand-written mapping.
REQUEST_TYPES = {
    "Unit": ({}, False, False),
    "BodyRequest": ({}, False, True),
    "AuthorizedRequest": ({}, True, False),
    "UserRequest": ({"username": "username"}, True, False),
    "UpdateRequest": ({"username": "username"}, True, True),
    "BookRequest": ({"title": "book_title"}, True, False),
    "AddBookRequest": ({}, True, True),
}


def path_params(template: str) -> list[str]:
    return re.findall(r"\{(\w+)\}", template)


@cache
def endpoints(with_lean: bool = True) -> dict[str, dict]:
    """with_lean=False: routes only (method, path, view function), for tools that never touch Lean."""
    entries = json.loads(MANIFEST.read_text(encoding="utf-8"))["endpoints"]
    if not with_lean:
        return {e["endpoint"]: {"endpoint": e["endpoint"], "method": e["method"], "path": e["path"],
                                "function": e["function"]} for e in entries}
    sys.path.insert(0, str(ROOT))
    from harness.translate import interface, load_tasks
    tasks = load_tasks()
    out = {}
    for entry in entries:
        name = entry["endpoint"]
        if name not in tasks:
            raise SystemExit(f"manifest endpoint {name} has no T1 task")
        declaration, signature = interface(tasks[name])
        request_type = signature.split("→")[0].strip().removeprefix("Common.")
        if request_type not in REQUEST_TYPES:
            raise SystemExit(f"{name}: request type {request_type} is not in REQUEST_TYPES")
        fields = REQUEST_TYPES[request_type][0]
        if sorted(fields.values()) != sorted(path_params(entry["path"])):
            raise SystemExit(f"{name}: path {entry['path']} does not fit {request_type} fields {fields}")
        out[name] = {"endpoint": name, "method": entry["method"], "path": entry["path"],
                     "function": entry["function"], "declaration": declaration, "signature": signature,
                     "request_type": request_type}
    missing = set(tasks) - set(out)
    if missing:
        raise SystemExit(f"T1 tasks without a manifest route: {sorted(missing)}")
    return out


def resolve(case: dict) -> dict:
    """The endpoint a case targets, from its method and path template only."""
    for route in endpoints(with_lean=False).values():
        if route["method"] == case["method"].upper() and route["path"] == case["path"]:
            if case.get("endpoint", route["endpoint"]) != route["endpoint"]:
                raise ValueError(f"{case.get('name')}: labelled {case['endpoint']} but route is {route['endpoint']}")
            given = sorted((case.get("params") or {}).keys())
            if given != sorted(path_params(route["path"])):
                raise ValueError(f"{case.get('name')}: params {given} do not fit {route['path']}")
            return route
    raise ValueError(f"{case.get('name')}: no VAmPI route {case['method']} {case['path']}")
