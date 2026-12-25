"""Static scope of a VAmPI view: the view function plus every app function it can call.

Shared by coverage_check.py (which lines count for an endpoint) and benchmarks/complexity.py.
The app runs with vulnerable=1, so the `else` side of `if vuln` can never run: it is left out everywhere.
"""
from __future__ import annotations

import ast
import warnings
from functools import cache
from pathlib import Path
from typing import NamedTuple

APP = Path(__file__).resolve().parents[2] / "data/raw/vampi/VAmPI"
VIEWS = ("api_views/users.py", "api_views/books.py", "api_views/main.py")
MODELS = ("models/user_model.py", "models/books_model.py")
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


class Function(NamedTuple):
    file: str       # relative to the app
    name: str       # "login_user", "User.get_user"
    node: ast.FunctionDef


@cache
def functions() -> dict[tuple[str, str], Function]:
    out = {}
    for file in VIEWS + MODELS:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")     # an invalid escape in a regex of the app
            tree = ast.parse((APP / file).read_text(encoding="utf-8"))
        for item in tree.body:
            if isinstance(item, FUNCTION):
                out[file, item.name] = Function(file, item.name, item)
            elif isinstance(item, ast.ClassDef):
                for method in item.body:
                    if isinstance(method, FUNCTION):
                        name = f"{item.name}.{method.name}"
                        out[file, name] = Function(file, name, method)
    return out


def is_vuln(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "vuln"


def live(node: ast.AST):
    """Every node that can run under `node`, without the `else` side of `if vuln`."""
    yield node
    skipped = node.orelse if isinstance(node, ast.If) and is_vuln(node.test) else []
    for child in ast.iter_child_nodes(node):
        if child not in skipped:
            yield from live(child)


def dead_lines(function: Function) -> set[int]:
    return {line for node in ast.walk(function.node) if isinstance(node, ast.If) and is_vuln(node.test)
            for child in node.orelse for line in range(child.lineno, child.end_lineno + 1)}


def body_lines(function: Function) -> set[int]:
    """Lines of the body: the `def` line itself runs at import, not when the endpoint is called."""
    return set(range(function.node.body[0].lineno, function.node.end_lineno + 1)) - dead_lines(function)


def callees(function: Function) -> list[Function]:
    known, found = functions(), []
    methods = [f for f in known.values() if "." in f.name]
    for node in live(function.node):
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        if isinstance(target, ast.Name):
            found += [known[function.file, target.id]] if (function.file, target.id) in known else []
            found += [f for f in methods if f.name == f"{target.id}.__init__"]
            # api_views/books.py imports the helpers of api_views/users.py
            if (function.file, target.id) not in known:
                found += [f for f in known.values() if f.file in VIEWS and f.name == target.id]
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            receiver = target.value.id
            named = [f for f in methods if f.name == f"{receiver}.{target.attr}"]
            # `user.encode_auth_token(...)`: the receiver is an instance, so match the method name alone
            found += named or [f for f in methods if f.name.split(".")[1] == target.attr
                               and receiver.lower() == f.name.split(".")[0].lower()]
    return found


def scope(file: str, name: str) -> list[Function]:
    pending, seen = [functions()[file, name]], []
    while pending:
        function = pending.pop(0)
        if function not in seen:
            seen.append(function)
            pending += callees(function)
    return seen


def decisions(function: Function) -> int:
    """Decision points: if, ternary, loop (also in a comprehension), except, case, and each extra and/or operand.
    `vuln` is a constant, so neither `if vuln` nor `vuln and ...` is a decision."""
    count = 0
    for node in live(function.node):
        if isinstance(node, (ast.If, ast.IfExp)):
            count += not is_vuln(node.test)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.comprehension, ast.match_case)):
            count += 1
            count += len(node.ifs) if isinstance(node, ast.comprehension) else 0
        elif isinstance(node, ast.BoolOp):
            count += max(sum(not is_vuln(v) for v in node.values) - 1, 0)
    return count
