"""Reproducibly extract VAmPI benchmark inputs without rewriting upstream code."""
from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]
TOOLCHAIN = (WORKSPACE / "lean-toolchain").read_text().strip()
RAW = ROOT / "data/raw/vampi/VAmPI"
OUT = ROOT / "data/processed/vampi"
COMMIT = "f16052dce83f05847133ec98f01c5193a41de7d8"
ENDPOINTS = {
    "auth_login": ("/users/v1/login", "post", "users.py", "login_user", ["API2:2023"]),
    "auth_register": ("/users/v1/register", "post", "users.py", "register_user", ["API3:2023"]),
    "user_get_details": ("/users/v1/{username}", "get", "users.py", "get_by_username", []),
    "user_update_email": ("/users/v1/{username}/email", "put", "users.py", "update_email", ["API4:2023"]),
    "user_update_password": ("/users/v1/{username}/password", "put", "users.py", "update_password", ["API1:2023"]),
    "user_delete": ("/users/v1/{username}", "delete", "users.py", "delete_user", []),
    "user_debug": ("/users/v1/_debug", "get", "users.py", "debug", ["API3:2023", "API8:2023"]),
    "user_list": ("/users/v1", "get", "users.py", "get_all_users", []),
    "user_me": ("/me", "get", "users.py", "me", []),
    "book_get_details": ("/books/v1/{book_title}", "get", "books.py", "get_by_title", ["API1:2023"]),
    "book_create": ("/books/v1", "post", "books.py", "add_new_book", []),
    "book_list": ("/books/v1", "get", "books.py", "get_all_books", []),
    "database_populate": ("/createdb", "get", "main.py", "populate_db", ["API8:2023"]),
    "home": ("/", "get", "main.py", "basic", []),
}


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    spec = yaml.safe_load((RAW / "openapi_specs/openapi3.yml").read_text())
    manifest = []
    for name, (route, method, module, function, owasp) in ENDPOINTS.items():
        directory = OUT / "endpoints" / name
        directory.mkdir(parents=True, exist_ok=True)
        source_path = RAW / "api_views" / module
        source = source_path.read_text()
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function)
        imports = [ast.get_source_segment(source, n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        # Preserve the selected function byte-for-byte; imports retain its original dependencies.
        extracted = "\n".join(imports) + "\n\n\n" + "\n".join(source.splitlines()[node.lineno - 1:node.end_lineno]) + "\n"
        (directory / "handler.py").write_text(extracted)
        operation_spec = {k: copy.deepcopy(v) for k, v in spec.items() if k != "paths"}
        operation_spec["paths"] = {route: {method: copy.deepcopy(spec["paths"][route][method])}}
        (directory / "spec.yaml").write_text(yaml.safe_dump(operation_spec, sort_keys=False))
        provenance = {
            "endpoint": name, "upstream_commit": COMMIT, "method": method.upper(), "path": route,
            "source": str(source_path.relative_to(ROOT)), "function": function,
            "source_lines": [node.lineno, node.end_lineno],
            "operation_id": spec["paths"][route][method]["operationId"],
            "configuration": {"vulnerable": 1, "tokentimetolive": 60},
            "owasp_2023": owasp,
            "dependencies": ["data/raw/vampi/VAmPI/api_views/users.py", "data/raw/vampi/VAmPI/api_views/json_schemas.py",
                             "data/raw/vampi/VAmPI/models/user_model.py", "data/raw/vampi/VAmPI/models/books_model.py",
                             "data/raw/vampi/VAmPI/config.py", "data/raw/vampi/VAmPI/app.py"],
            "extraction_contract": "Exact function source plus original imports; dependency slice, not standalone Flask application.",
        }
        write_json(directory / "provenance.json", provenance)
        manifest.append(provenance)
    write_json(OUT / "manifest.json", {"upstream_commit": COMMIT, "endpoints": manifest})

    entities = {}
    for model, filename in [("User", "user_model.py"), ("Book", "books_model.py")]:
        tree = ast.parse((RAW / "models" / filename).read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == model)
        fields = {}
        relationships = {}
        table = ""
        for node in cls.body:
            if not isinstance(node, ast.Assign):
                continue
            name = node.targets[0].id
            value = node.value
            if name == "__tablename__":
                table = ast.literal_eval(value)
            elif isinstance(value, ast.Call) and ast.unparse(value.func) == "db.Column":
                options = {kw.arg: ast.literal_eval(kw.value) for kw in value.keywords}
                type_node = value.args[0]
                type_name = ast.unparse(type_node)
                field = {"sqlalchemy_type": type_name, "nullable": options.get("nullable", not options.get("primary_key", False)),
                         "primary_key": options.get("primary_key", False),
                         "unique": options.get("unique", False) or options.get("primary_key", False),
                         "declared_unique": options.get("unique", False),
                         "autoincrement": options.get("autoincrement", "auto")}
                if "default" in options:
                    field["default"] = options["default"]
                for arg in value.args[1:]:
                    if isinstance(arg, ast.Call) and ast.unparse(arg.func) == "ForeignKey":
                        field["foreign_key"] = ast.literal_eval(arg.args[0])
                fields[name] = field
            elif isinstance(value, ast.Call) and ast.unparse(value.func) == "relationship":
                relationships[name] = {"target": ast.literal_eval(value.args[0]),
                                       "options": {kw.arg: ast.literal_eval(kw.value) if isinstance(kw.value, ast.Constant)
                                                   else {"source_expression": ast.unparse(kw.value)} for kw in value.keywords}}
        entities[model] = {"table": table, "fields": fields, "relationships": relationships,
                           "source": f"data/raw/vampi/VAmPI/models/{filename}"}
    write_json(OUT / "schema/schema.json", {
        "schema_version": "1.0", "upstream_commit": COMMIT, "entities": entities,
        "notes": ["Passwords are stored directly, not as password hashes.",
                  "JWT is not a database entity; sub contains username, not numeric user id.",
                  "String(128) is declared but SQLite does not enforce a VARCHAR length limit.",
                  "book_title is globally unique; controller duplicate check is owner-scoped.",
                  "No on-delete cascade is declared; bulk user deletion can leave orphan books under default SQLite settings.",
                  "SQLAlchemy autoincrement=True does not enable SQLite AUTOINCREMENT table mode; deleted maximum row IDs can be reused."]})

    base = {
        "schema_version": "1.0", "target_api": "vampi", "lean_toolchain": TOOLCHAIN,
        "path_base": str(ROOT.relative_to(WORKSPACE)),
        "upstream_commit": COMMIT, "split": "ground_truth_seed",
        "assumptions_document": "formal_ground_truth/MODELING.md",
        "evaluation": {"compile_command": "lake build", "working_directory": ".",
                       "forbidden": ["sorry", "admit", "new axioms"],
                       "requirements": ["Preserve fixed model and property declarations for proof tasks.",
                                        "Check semantic behavior, not only compilation.",
                                        "Patch must retain successful authorized examples."]},
    }
    prop = "formal_ground_truth/VampiFormal/Properties/Invariants.lean"
    proofs = "formal_ground_truth/VampiFormal/Properties/Proofs.lean"
    v1 = "formal_ground_truth/VampiFormal/V1_Vulnerable/Users.lean"
    v2 = "formal_ground_truth/VampiFormal/V2_Patched/Users.lean"
    tasks = [
        ("T1_formalization/task_vampi_001.json", {
            "task_id": "T1_vampi_001", "task_type": "T1_formalization", "name": "Faithful email update: token subject, not URL target",
            "endpoint": "user_update_email", "inputs": {
                "openapi_spec": "data/processed/vampi/endpoints/user_update_email/spec.yaml",
                "source_code": "data/processed/vampi/endpoints/user_update_email/handler.py",
                "provenance": "data/processed/vampi/endpoints/user_update_email/provenance.json",
                "database_schema": "data/processed/vampi/schema/schema.json",
                "common_context": "formal_ground_truth/VampiFormal/Common/State.lean"},
            "natural_language_requirement": "Formalize validation before authentication, vulnerable regex, subject-based update and HTTP 204. Do not invent URL-target BOLA.",
            "expected_output": {"kind": "lean_model", "declarations": ["VampiFormal.V1.handleUpdateEmail"]},
            "ground_truth": {"model": v1, "declaration": "VampiFormal.V1.handleUpdateEmail"}}),
        ("T2_property_spec/task_prop_bola_001.json", {
            "task_id": "T2_prop_bola_001", "task_type": "T2_property_spec", "name": "Specify password ownership and frame conditions",
            "endpoint": "user_update_password", "inputs": {"model_context": v1},
            "natural_language_requirement": "An authenticated caller must not change another account's password. A forbidden cross-account request leaves persistent state unchanged. Authorized changes must remain possible.",
            "expected_output": {"kind": "lean_property", "declarations": ["VampiFormal.Properties.PasswordOwnerOnly", "VampiFormal.Properties.PasswordFrame", "VampiFormal.Properties.CrossAccountDenied"]},
            "ground_truth": {"property": prop, "declarations": ["VampiFormal.Properties.PasswordOwnerOnly", "VampiFormal.Properties.PasswordFrame", "VampiFormal.Properties.CrossAccountDenied"]}}),
        ("T3_proof_generation/task_proof_bola_001.json", {
            "task_id": "T3_proof_bola_001", "task_type": "T3_proof_generation", "name": "Prove patched password ownership",
            "endpoint": "user_update_password", "inputs": {"model": v2, "property": prop},
            "expected_output": {"kind": "lean_proof", "theorem": "VampiFormal.Properties.patchedPasswordOwnerOnly"},
            "ground_truth": {"proof": proofs, "theorem": "VampiFormal.Properties.patchedPasswordOwnerOnly"}}),
        ("T4_patch_generation/task_patch_bola_001.json", {
            "task_id": "T4_patch_bola_001", "task_type": "T4_patch_generation", "name": "Counterexample and repair of cross-account password update",
            "endpoint": "user_update_password", "inputs": {"buggy_model": v1, "property": prop},
            "natural_language_requirement": "Exhibit an authenticated name1 caller changing name2's password in V1, then require subject=URL username before any write. Preserve authorized success.",
            "expected_output": {"kind": "counterexample_patch_and_proof", "preserve": ["validation and error behavior outside the stated authorization delta", "authorized success"]},
            "ground_truth": {"patched_model": v2, "proof": proofs,
                             "counterexample": "VampiFormal.Properties.vulnerablePasswordCounterexample",
                             "theorem": "VampiFormal.Properties.patchedPasswordOwnerOnly",
                             "positive_example": "VampiFormal.Properties.patchedPasswordAuthorizedSuccess"}}),
        ("T5_api_evolution/task_evolution_001.json", {
            "task_id": "T5_evolution_001", "task_type": "T5_api_evolution", "name": "Explicit email URL ownership contract in benchmark-designed V2",
            "endpoint": "user_update_email", "inputs": {"v1_model": v1, "v2_model": v2, "original_spec": "data/processed/vampi/evolution/EmailV1Contract.lean",
                "delta": "data/processed/vampi/evolution/email_v2_delta.json",
                "v1_openapi": "data/processed/vampi/endpoints/user_update_email/spec.yaml"},
            "natural_language_requirement": "V1 ignores the URL username and changes only the token owner's email. For schema-valid authenticated requests, V2 rejects a different URL username with 403 and no writes; retain schema-before-auth validation, email isolation, and prove the stronger success-to-URL-ownership contract.",
            "expected_output": {"kind": "updated_openapi_property_and_proof"},
            "ground_truth": {"updated_openapi": "data/processed/vampi/evolution/email_v2_spec.yaml",
                             "property": prop, "proof": proofs,
                             "theorem": "VampiFormal.Properties.patchedEmailPathOwnerOnly",
                             "retained_theorem": "VampiFormal.Properties.patchedEmailIsolation"},
            "version_note": "V2 is designed for this benchmark; it is not an upstream VAmPI release."}),
    ]
    for name, task in tasks:
        write_json(ROOT / "benchmark_tasks" / name, {**base, **task})
    evolution = OUT / "evolution"
    evolution.mkdir(parents=True, exist_ok=True)
    (evolution / "EmailV1Contract.lean").write_text(
        "import VampiFormal.Common.State\n\n"
        "namespace VampiFormal.Evolution\nopen Common\n\n"
        "/-- Original V1 contract: only the token owner's email can change.\n"
        "No URL-ownership contract is supplied in this evolution input. -/\n"
        "def OriginalEmailIsolation\n"
        "    (handler : UpdateRequest → State → ApiResponse × State) : Prop :=\n"
        "  ∀ req s token subject,\n"
        "    authenticate req.authorization s = .accepted token → token.subject = some subject →\n"
        "    (handler req s).2 = s ∨ ∃ email, (handler req s).2 = setEmail s subject email\n\n"
        "end VampiFormal.Evolution\n")
    write_json(evolution / "email_v2_delta.json", {
        "version_origin": "benchmark-designed", "from": "V1_Vulnerable", "to": "V2_Patched",
        "endpoint": "user_update_email", "changes": [
            "Retain schema validation before authentication.",
            "After authentication require JWT subject equal to URL username; mismatch returns 403 without mutation.",
            "Use a linear ASCII email validator, replacing the vulnerable Python regex.",
            "Retain successful updates as HTTP 204 with no wire body."],
        "retained_property": "EmailIsolation", "new_property": "EmailPathOwnerOnly"})
    evolved = copy.deepcopy(yaml.safe_load((OUT / "endpoints/user_update_email/spec.yaml").read_text()))
    evolved["info"]["version"] = "benchmark-v2"
    op = evolved["paths"]["/users/v1/{username}/email"]["put"]
    op["description"] = "Update the authenticated user's email; URL username must equal token subject. Linear ASCII validation."
    op["requestBody"]["content"]["application/json"]["schema"]["required"] = ["email"]
    op["responses"]["403"] = {"description": "URL username differs from authenticated subject; no state change."}
    (evolution / "email_v2_spec.yaml").write_text(yaml.safe_dump(evolved, sort_keys=False))


if __name__ == "__main__":
    main()
