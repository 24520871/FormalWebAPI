"""Offline feasibility probe for PastaLean's real Python-AST frontend.

This does not produce a benchmark Candidate/Impl/Spec. Run only with a pinned,
trusted external checkout; importing the checkout executes third-party code.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HANDLER = ROOT / "benchmarks/vampi/data/processed/vampi/endpoints/user_update_email/handler.py"


def unsupported_calls(node: object) -> list[str]:
    """Report each fallback exactly once, without counting its nested IR nodes."""
    found = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            func = value.get("func")
            if (value.get("node_type") == "Call" and isinstance(func, dict)
                    and func.get("node_type") == "Name"
                    and func.get("id") == "pyUnsupported"):
                args = value.get("args", [])
                found.append(args[0].get("value", "") if args else "")
                return
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(node)
    return found


def response_fragment(tree: ast.Module) -> str:
    """Extract the existing responseObject assignment, not a rewritten handler."""
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "responseObject"
                        for target in node.targets)):
            func = ast.FunctionDef(
                name="response_payload_fragment",
                args=ast.arguments(posonlyargs=[], args=[ast.arg(arg="user")],
                                   vararg=None, kwonlyargs=[], kw_defaults=[],
                                   kwarg=None, defaults=[]),
                body=[node, ast.Return(value=ast.Name(id="responseObject", ctx=ast.Load()))],
                decorator_list=[], returns=None, type_comment=None)
            return ast.unparse(ast.fix_missing_locations(ast.Module(body=[func], type_ignores=[])))
    raise ValueError("responseObject assignment not found; source contract changed")


def probe(checkout: Path, source: Path) -> dict:
    checkout = checkout.resolve(strict=True)
    source = source.resolve(strict=True)
    if not (checkout / "src/transpile/node_visitor.py").is_file():
        raise ValueError("Expected a PastaLean checkout with src/transpile/node_visitor.py")
    commit = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                                     text=True).strip()
    upstream_toolchain = (checkout / "lean-toolchain").read_text().strip()
    local_toolchain = (ROOT / "lean-toolchain").read_text().strip()
    # The module is imported only from the explicitly supplied checkout.
    sys.path.insert(0, str(checkout))
    visitor = importlib.import_module("src.transpile.node_visitor").ASTToJsonLeanVisitorBase
    code = source.read_text(encoding="utf-8")
    tree = ast.parse(code)
    try:
        strict_ir = visitor(code, best_effort=False, module_dir=source.parent).visit(tree)
        strict_result = {"ir_generated": True, "unsupported_count": len(unsupported_calls(strict_ir))}
    except (NotImplementedError, ValueError, TypeError) as error:
        strict_result = {"ir_generated": False, "error": f"{type(error).__name__}: {error}"[:300]}
    ir = visitor(code, best_effort=True, module_dir=source.parent).visit(tree)
    skipped = unsupported_calls(ir)
    fragment = response_fragment(tree)
    fragment_ir = visitor(fragment, best_effort=True).visit(ast.parse(fragment))
    return {
        "tool": "PastaLean AST/JSON frontend (not Lean backend)",
        "pastalean_commit": commit,
        "source": str(source.relative_to(ROOT)) if source.is_relative_to(ROOT) else str(source),
        "source_sha256": hashlib.sha256(code.encode()).hexdigest(),
        "python_ast_parsed": True,
        "strict_frontend": strict_result,
        "full_handler_ir_generated": True,
        "unsupported_count": len(skipped),
        "unsupported_statements": skipped,
        "full_handler_faithful": not skipped,
        "extracted_fragment": "responseObject assignment and return only",
        "fragment_sha256": hashlib.sha256(fragment.encode()).hexdigest(),
        "fragment_unsupported_count": len(unsupported_calls(fragment_ir)),
        "project_lean_toolchain": local_toolchain,
        "pastalean_lean_toolchain": upstream_toolchain,
        "lean_backend_checked": False,
        "python_lean_traces_compared": False,
        "note": "Frontend support is not Lean compilation, executable equivalence, or proof.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True, help="Pinned external PastaLean checkout")
    parser.add_argument("--source", type=Path, default=HANDLER)
    args = parser.parse_args()
    print(json.dumps(probe(args.checkout, args.source), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
