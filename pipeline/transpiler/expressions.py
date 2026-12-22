"""Typed pure terms. Port of the supported subset of leanfran MethodModel.java
(binary, convert, cond, invoke) to Python and Lean 4.15. See third_party/README.md.
Java method calls with effects are handled by the statement compiler instead.
"""
from __future__ import annotations

from dataclasses import dataclass
from gen_router import lean_str


class Unsupported(Exception):
    def __init__(self, node: dict, reason: str):
        super().__init__(reason)
        self.line = node.get("line")
        self.file = node.get("file")


def require(condition, node, reason):
    if not condition:
        raise Unsupported(node, reason)


def quote(s):
    return lean_str(s).replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def canonical(java):
    return {"long": "Int64", "Long": "Int64", "int": "Int32", "Integer": "Int32",
            "boolean": "Bool", "Boolean": "Bool"}.get(java, java)


@dataclass(frozen=True)
class Term:
    typ: str
    code: str
    store: str = ""

    def convert(self, target, node):
        if target == self.typ:
            return self
        if self.typ == "Int32" and target == "Int64":
            return Term(target, f"(Int32.toInt64 {self.code})")
        raise Unsupported(node, f"unsupported conversion {self.typ} to {target}")


NUMBERS = {"Int32", "Int64"}
COMPARISONS = {"LESS_THAN": "<", "LESS_THAN_EQUAL": "≤", "GREATER_THAN": ">", "GREATER_THAN_EQUAL": "≥"}
ARITHMETIC = {"PLUS": "+", "MINUS": "-", "MULTIPLY": "*"}
BOOLEAN = {"CONDITIONAL_AND": "&&", "CONDITIONAL_OR": "||"}


def promote(a, b, node):
    if a.typ == b.typ:
        return a, b
    require({a.typ, b.typ} == NUMBERS, node, "incompatible operands")
    return a.convert("Int64", node), b.convert("Int64", node)


def binary(node, a, b):
    op = node["kind"]
    a, b = promote(a, b, node)
    x, y = a.code, b.code
    if op in BOOLEAN and a.typ == "Bool":
        return Term("Bool", f"({x} {BOOLEAN[op]} {y})")
    if op in ("EQUAL_TO", "NOT_EQUAL_TO"):
        require(a.typ in NUMBERS | {"Bool"} and node.get("primitiveEquality") == "true",
                node, "reference identity or unresolved equality")
        return Term("Bool", f"({x} {'==' if op == 'EQUAL_TO' else '!='} {y})")
    if a.typ in NUMBERS:
        if op in COMPARISONS:
            return Term("Bool", f"(decide ({x} {COMPARISONS[op]} {y}))")
        if op in ARITHMETIC:
            return Term(a.typ, f"({x} {ARITHMETIC[op]} {y})")
    if op == "PLUS" and a.typ == "String":
        return Term("String", f"({x} ++ {y})")
    raise Unsupported(node, f"operator {op} on {a.typ}")


def pure(node, env, invoke):
    """Delegate application-specific calls to invoke. Never evaluate a Java expression in Python."""
    k = node["kind"]
    def expr(child):
        return pure(child, env, invoke)
    if k == "IDENTIFIER":
        require(node["name"] in env, node, f"unbound variable {node['name']}")
        return env[node["name"]]
    if k in ("INT_LITERAL", "LONG_LITERAL"):
        t = "Int32" if k == "INT_LITERAL" else "Int64"
        return Term(t, f"({node['value']} : {t})")
    if k == "BOOLEAN_LITERAL":
        return Term("Bool", node["value"])
    if k == "STRING_LITERAL":
        return Term("String", quote(node["value"]))
    if "left" in node:
        return binary(node, expr(node["left"]), expr(node["right"]))
    if k == "CONDITIONAL_EXPRESSION":
        test = expr(node["test"]).convert("Bool", node)
        a, b = promote(expr(node["then"]), expr(node["else"]), node)
        require(not a.store and not b.store, node, "conditional reference alias")
        return Term(a.typ, f"(if {test.code} then {a.code} else {b.code})")
    if k in ("LOGICAL_COMPLEMENT", "UNARY_MINUS", "UNARY_PLUS"):
        arg = expr(node["expr"])
        if k == "LOGICAL_COMPLEMENT":
            return Term("Bool", f"(!{arg.convert('Bool', node).code})")
        require(arg.typ in NUMBERS, node, "unary numeric operator")
        return arg if k == "UNARY_PLUS" else Term(arg.typ, f"(-{arg.code})")
    if k == "METHOD_INVOCATION":
        recv = node.get("receiver", {})
        if recv.get("name") in env or recv.get("kind") not in (None, "IDENTIFIER"):
            r = expr(recv)
            name, args = node["name"], node["args"]
            if r.typ == "String" and name == "length" and not args:
                return Term("Int32", f"(Int32.ofNat (utf16Units {r.code}).length)")
            if name == "equals" and len(args) == 1 and r.typ in NUMBERS | {"String", "Bool"}:
                x = expr(args[0]).convert(r.typ, node)
                return Term("Bool", f"({r.code} == {x.code})")
            if r.typ == "String" and name == "isEmpty" and not args:
                return Term("Bool", f"(String.isEmpty {r.code})")
            if r.typ.startswith(("List<", "Collection<")) and not args:
                if name == "size":
                    return Term("Int32", f"(Int32.ofNat (List.length {r.code}))")
                if name == "isEmpty":
                    return Term("Bool", f"(List.isEmpty {r.code})")
        return invoke(node, env)
    raise Unsupported(node, f"unsupported expression {k}")
