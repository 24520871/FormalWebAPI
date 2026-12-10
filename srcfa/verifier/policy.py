"""Parse a closed expression language and emit Lean from its AST.

No original payload text is spliced into Lean. This parser, the fixed wrapper,
Lean type/environment audit and sandbox collectively enforce the MVP boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

from ..schemas import Interface


class PolicyRejected(ValueError):
    pass


@dataclass(frozen=True)
class Expr:
    kind: str
    text: str = ""
    children: tuple["Expr", ...] = ()

    def lean(self) -> str:
        if self.kind in ("atom", "string"):
            return self.text
        if self.kind == "unary":
            return f"({self.text} {self.children[0].lean()})"
        if self.kind == "binary":
            return f"({self.children[0].lean()} {self.text} {self.children[1].lean()})"
        if self.kind == "if":
            a, b, c = (child.lean() for child in self.children)
            return f"(if {a} then {b} else {c})"
        raise PolicyRejected("unknown expression node")


OPERATORS = {"||": 10, "&&": 20, "==": 30, "!=": 30, "<": 30, "<=": 30,
             ">": 30, ">=": 30, "+": 40, "-": 40, "*": 50}
TOKEN = re.compile(r"\s+|[A-Za-z][A-Za-z0-9_]*|[0-9]+|\|\||&&|==|!=|<=|>=|[()!+*<>-]")


def tokenize(body: str) -> tuple[str, ...]:
    if not body or len(body.encode("utf-8")) > 65536:
        raise PolicyRejected("empty or oversized implementation expression")
    tokens, position = [], 0
    while position < len(body):
        if body[position] == '"':
            try:
                value, size = json.JSONDecoder().raw_decode(body[position:])
            except ValueError:
                raise PolicyRejected("invalid string literal") from None
            if not isinstance(value, str) or any((ord(c) < 32 and c not in "\n\r\t") or 0xD800 <= ord(c) <= 0xDFFF for c in value):
                raise PolicyRejected("unsupported string escape")
            tokens.append(json.dumps(value, ensure_ascii=False))
            position += size
        else:
            match = TOKEN.match(body, position)
            if match is None:
                raise PolicyRejected("unsupported token or command")
            token = match.group()
            position = match.end()
            if not token.isspace():
                tokens.append(token)
        if len(tokens) > 1024:
            raise PolicyRejected("expression token limit")
    return tuple(tokens)


class Parser:
    def __init__(self, tokens: tuple[str, ...], arity: int):
        self.tokens, self.index = tokens, 0
        self.names = {f"arg{i}" for i in range(arity)}

    def take(self) -> str:
        if self.index >= len(self.tokens):
            raise PolicyRejected("incomplete expression")
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, expected: str) -> None:
        if self.take() != expected:
            raise PolicyRejected("unexpected expression syntax")

    def expr(self, minimum: int = 0, depth: int = 0) -> Expr:
        if depth > 32:
            raise PolicyRejected("expression nesting limit")
        token = self.take()
        if token == "(":
            left = self.expr(depth=depth + 1)
            self.expect(")")
        elif token in ("!", "-", "decide"):
            left = Expr("unary", token, (self.expr(60, depth + 1),))
        elif token == "if":
            condition = self.expr(depth=depth + 1)
            self.expect("then")
            yes = self.expr(depth=depth + 1)
            self.expect("else")
            no = self.expr(depth=depth + 1)
            left = Expr("if", children=(condition, yes, no))
        elif token in self.names or token in ("true", "false"):
            left = Expr("atom", token)
        elif token.isascii() and token.isdecimal() and len(token) <= 256:
            left = Expr("atom", str(int(token)))
        elif token.startswith('"'):
            left = Expr("string", token)
        else:
            raise PolicyRejected("identifier/declaration outside the expression allowlist")
        while self.index < len(self.tokens):
            op = self.tokens[self.index]
            precedence = OPERATORS.get(op, -1)
            if precedence < minimum:
                break
            self.index += 1
            right = self.expr(precedence + 1, depth + 1)
            left = Expr("binary", op, (left, right))
        return left


def parse_expression(body: str, interface: Interface) -> Expr:
    parser = Parser(tokenize(body), len(interface.input_types))
    result = parser.expr()
    if parser.index != len(parser.tokens):
        raise PolicyRejected("extra declarations or unsupported trailing syntax")
    return result


def implementation(body: str, interface: Interface) -> str:
    expression = parse_expression(body, interface)
    arguments = " ".join(f"(arg{i} : {typ})" for i, typ in enumerate(interface.input_types))
    return ("import Init\nset_option linter.unusedVariables false\nnamespace SRCFA.Generated\n"
            f"def {interface.lean_name} {arguments} : {interface.output_type} :=\n  {expression.lean()}\n"
            "end SRCFA.Generated\n")
