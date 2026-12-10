from __future__ import annotations

import ast
from typing import Literal

from ..schemas import Identifier, NonnegativeInt, Record, SequenceOf, TypedValue, Versioned
from ..serialization import canonical_bytes, digest
from ..tasks import LoadedTask


SUPPORTED_NODES = {
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.If,
    ast.Name, ast.Load, ast.Constant, ast.UnaryOp, ast.BinOp, ast.BoolOp, ast.Compare,
    ast.Not, ast.USub, ast.UAdd, ast.Add, ast.Sub, ast.Mult, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
}


class Branch(Record):
    id: Identifier
    line: int
    successor: int
    direction: Literal["true", "false"]


class Boundary(Record):
    argument: NonnegativeInt
    value: int
    line: int


class SourceSpan(Record):
    id: Identifier
    file: str
    kind: str
    line: int
    column: int
    end_line: int
    end_column: int
    text: str


class SourceAnalysis(Versioned):
    source_file: str
    function_line: int
    parameter_names: SequenceOf[str]
    supported_features: SequenceOf[str]
    unsupported_features: SequenceOf[str]
    branches: SequenceOf[Branch]
    boundaries: SequenceOf[Boundary]
    source_spans: SequenceOf[SourceSpan]
    dependency_context: SequenceOf[str] = ()
    abstraction_assumptions: SequenceOf[str] = ("pure total scalar functions only", "no implicit Python truthiness")


def analyze(loaded: LoadedTask) -> SourceAnalysis:
    task = loaded.task
    unsupported, features, branches, boundaries, spans = [], set(), [], [], []
    name = loaded.source[0][0]
    text = loaded.source[0][1].decode("utf-8")
    parameters, function_line = [], 0
    try:
        module = ast.parse(text, filename=name)
    except (SyntaxError, ValueError, RecursionError):
        module = ast.Module(body=[], type_ignores=[])
        unsupported.append("invalid Python syntax")
    if len(loaded.source) != 1:
        unsupported.append("multi-file source boundary")
    functions = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == task.source.entrypoint]
    if len(functions) != 1 or len(module.body) != 1:
        unsupported.append("expected exactly one top-level function, without imports or initialization")
    function = functions[0] if len(functions) == 1 else None
    if function:
        function_line = function.lineno
        args = function.args
        parameters = [a.arg for a in args.args]
        if (function.decorator_list or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg
                or args.defaults or args.kw_defaults or len(parameters) != len(task.interface.input_types)):
            unsupported.append("decorators, defaults or unsupported signature")
        for annotation in [*(a.annotation for a in args.args), function.returns]:
            if annotation is not None and not (isinstance(annotation, ast.Name) and annotation.id in ("int", "bool", "str")):
                unsupported.append("nontrivial runtime type annotations")
        types = dict(zip(parameters, task.interface.input_types))

        def span(node):
            coordinates = [node.lineno, node.col_offset, node.end_lineno, node.end_col_offset]
            identity = digest(canonical_bytes([loaded.source_digest, name, type(node).__name__, coordinates]))[7:31]
            spans.append(SourceSpan(id="node-" + identity, file=name, kind=type(node).__name__, line=node.lineno,
                                   column=node.col_offset, end_line=node.end_lineno, end_column=node.end_col_offset,
                                   text=ast.get_source_segment(text, node) or ""))

        def infer(node):
            span(node)
            features.add(type(node).__name__)
            if isinstance(node, ast.Name) and node.id in types:
                return types[node.id]
            if isinstance(node, ast.Constant) and type(node.value) in (bool, int, str):
                return {bool: "Bool", int: "Int", str: "String"}[type(node.value)]
            if isinstance(node, ast.UnaryOp):
                kind = infer(node.operand)
                if isinstance(node.op, ast.Not) and kind == "Bool":
                    return "Bool"
                if isinstance(node.op, (ast.USub, ast.UAdd)) and kind == "Int":
                    return "Int"
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                if infer(node.left) == infer(node.right) == "Int":
                    return "Int"
            if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
                if all(infer(n) == "Bool" for n in node.values):
                    return "Bool"
            if isinstance(node, ast.Compare) and all(isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops):
                operands = [node.left, *node.comparators]
                kinds = [infer(n) for n in operands]
                if len(set(kinds)) == 1 and kinds[0] in ("Int", "Bool", "String"):
                    if kinds[0] != "Int" and any(not isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops):
                        unsupported.append(f"ordering non-integer values at line {node.lineno}")
                    for left, right in zip(operands, operands[1:]):
                        for variable, constant in ((left, right), (right, left)):
                            number = None
                            if isinstance(constant, ast.Constant) and type(constant.value) is int:
                                number = constant.value
                            elif (isinstance(constant, ast.UnaryOp) and isinstance(constant.op, ast.USub)
                                  and isinstance(constant.operand, ast.Constant) and type(constant.operand.value) is int):
                                number = -constant.operand.value
                            if isinstance(variable, ast.Name) and variable.id in parameters and number is not None:
                                boundaries.append(Boundary(argument=parameters.index(variable.id), value=number, line=node.lineno))
                    return "Bool"
            unsupported.append(f"unsupported expression {type(node).__name__} at line {node.lineno}")
            return "Unsupported"

        def block(nodes, following):
            for index, node in enumerate(nodes):
                span(node)
                features.add(type(node).__name__)
                successor = nodes[index + 1].lineno if index + 1 < len(nodes) else following
                if isinstance(node, ast.Return) and node.value is not None:
                    if infer(node.value) != task.interface.output_type:
                        unsupported.append(f"return type inconsistent with contract at line {node.lineno}")
                elif isinstance(node, ast.If):
                    if infer(node.test) != "Bool":
                        unsupported.append(f"Python truthiness is unsupported at line {node.lineno}")
                    for direction, target in (("true", node.body[0].lineno), ("false", node.orelse[0].lineno if node.orelse else successor)):
                        if target == node.lineno:
                            unsupported.append(f"same-line conditional tracing at line {node.lineno}")
                        identity = digest(canonical_bytes([loaded.source_digest, name, node.lineno, node.col_offset, direction]))[7:23]
                        branches.append(Branch(id="branch-" + identity, line=node.lineno, successor=target, direction=direction))
                    block(node.body, successor)
                    block(node.orelse, successor)
                else:
                    unsupported.append(f"unsupported statement {type(node).__name__} at line {node.lineno}")

        def returns(nodes):
            return any(isinstance(n, ast.Return) or (isinstance(n, ast.If) and returns(n.body) and returns(n.orelse)) for n in nodes)

        block(function.body, -function.lineno)
        if not returns(function.body):
            unsupported.append("source may fall through without a declared return")
    dependencies = []
    for node in ast.walk(module):
        if type(node) not in SUPPORTED_NODES:
            unsupported.append(f"unsupported AST node {type(node).__name__} at line {getattr(node, 'lineno', 0)}")
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Call, ast.Raise)):
            dependencies.append(f"{type(node).__name__}:{name}:{node.lineno}:" + (ast.get_source_segment(text, node) or "")[:512])
    return SourceAnalysis(schema_version=1, source_file=name, function_line=function_line,
                          parameter_names=parameters, supported_features=sorted(features), unsupported_features=sorted(set(unsupported)),
                          branches=branches, boundaries=boundaries,
                          source_spans=sorted({s.id: s for s in spans}.values(), key=lambda s: (s.line, s.column, s.kind)),
                          dependency_context=dependencies)
