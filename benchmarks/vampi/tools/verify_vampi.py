"""Validate artifacts and replay Lean V1 against original Python controllers.

Use Python 3.10 with tools/verification-requirements.txt. Connexion routing and
DDL failures are outside this handler-level replay. Original model/controller
files are imported unchanged; only config/bootstrap and token byte names adapt.
"""
from __future__ import annotations

import ast
import argparse
import importlib
import importlib.metadata
import json
import subprocess
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]
TOOLCHAIN = (WORKSPACE / "lean-toolchain").read_text().strip()
RAW = ROOT / "data/raw/vampi/VAmPI"


def check_artifacts() -> dict:
    lockfile = json.loads((WORKSPACE / "lake-manifest.json").read_text())
    assert lockfile["packages"] == [], "Current Lean baseline allows core/Std only; review a dependency change explicitly"
    for benchmark in (WORKSPACE / "benchmarks").iterdir():
        if benchmark.is_dir():
            for filename in ["lean-toolchain", "lakefile.lean", "lakefile.toml", "lake-manifest.json"]:
                assert not (benchmark / filename).exists(), f"Nested Lean configuration bypasses shared baseline: {benchmark / filename}"
    manifest = json.loads((ROOT / "data/processed/vampi/manifest.json").read_text())
    original_spec = yaml.safe_load((RAW / "openapi_specs/openapi3.yml").read_text())
    lean_sources = "\n".join(p.read_text() for p in (ROOT / "formal_ground_truth").rglob("*.lean"))
    for entry in manifest["endpoints"]:
        endpoint = ROOT / "data/processed/vampi/endpoints" / entry["endpoint"]
        extracted = yaml.safe_load((endpoint / "spec.yaml").read_text())
        operation = extracted["paths"][entry["path"]][entry["method"].lower()]
        assert operation == original_spec["paths"][entry["path"]][entry["method"].lower()]
        assert extracted["components"] == original_spec["components"]
        source_tree = ast.parse((ROOT / entry["source"]).read_text())
        extracted_tree = ast.parse((endpoint / "handler.py").read_text())
        source_fn = next(n for n in source_tree.body if isinstance(n, ast.FunctionDef) and n.name == entry["function"])
        extracted_fn = next(n for n in extracted_tree.body if isinstance(n, ast.FunctionDef))
        assert ast.dump(source_fn, include_attributes=False) == ast.dump(extracted_fn, include_attributes=False)
        assert (ROOT / entry["source"]).read_text().splitlines()[source_fn.lineno - 1:source_fn.end_lineno] == (endpoint / "handler.py").read_text().splitlines()[-(source_fn.end_lineno - source_fn.lineno + 1):]
        for path in entry["dependencies"]:
            assert (ROOT / path).is_file(), path
    tasks = list((ROOT / "benchmark_tasks").rglob("*.json"))
    ids = []

    def check_references(value):
        if isinstance(value, dict):
            for child in value.values():
                check_references(child)
        elif isinstance(value, list):
            for child in value:
                check_references(child)
        elif isinstance(value, str):
            if value.startswith(("data/", "formal_ground_truth/")):
                assert (ROOT / value).is_file(), value
            if value.startswith("VampiFormal."):
                declaration = value.rsplit(".", 1)[-1]
                assert any(f"{kind} {declaration}" in lean_sources for kind in ["def", "theorem", "abbrev"]), value

    for path in tasks:
        task = json.loads(path.read_text())
        ids.append(task["task_id"])
        assert task["lean_toolchain"] == TOOLCHAIN, path
        assert task["path_base"] == str(ROOT.relative_to(WORKSPACE)), path
        assert task["evaluation"]["working_directory"] == ".", path
        check_references(task)
        assert task["inputs"] and task["expected_output"]
        if task["task_type"] != "T1_formalization":
            assert task["ground_truth"]
    assert len(ids) == len(set(ids)) == 5
    schema = json.loads((ROOT / "data/processed/vampi/schema/schema.json").read_text())
    assert set(schema["entities"]["User"]["fields"]) == {"id", "username", "password", "email", "admin"}
    assert set(schema["entities"]["Book"]["fields"]) == {"id", "book_title", "secret_content", "user_id"}
    for path in (ROOT / "data/processed").rglob("*.yaml"):
        yaml.safe_load(path.read_text())
    for path in (ROOT / "data/processed").rglob("*.json"):
        json.loads(path.read_text())
    return {"endpoint_slices": len(manifest["endpoints"]), "tasks": len(tasks), "references": "valid"}


def source_replay(*, email_traces: bool = False) -> dict | list[dict]:
    from flask import Flask
    from flask_sqlalchemy import SQLAlchemy
    import jwt

    app = Flask("vampi-source-replay")
    app.config.update(SECRET_KEY="random", SQLALCHEMY_DATABASE_URI="sqlite:///:memory:", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db = SQLAlchemy(app)
    config = types.ModuleType("config")
    config.db = db
    config.vuln_app = types.SimpleNamespace(app=app)
    bootstrap = types.ModuleType("app")
    bootstrap.vuln = 1
    bootstrap.alive = 60
    sys.modules["config"] = config
    sys.modules["app"] = bootstrap
    sys.path.insert(0, str(RAW))
    User = importlib.import_module("models.user_model").User
    Book = importlib.import_module("models.books_model").Book
    users = importlib.import_module("api_views.users")
    books = importlib.import_module("api_views.books")
    main = importlib.import_module("api_views.main")
    user_model = importlib.import_module("models.user_model")

    def seed():
        db.session.remove()
        db.drop_all()
        db.create_all()
        for index, (name, password, email, admin, choice) in enumerate([
            ("name1", "pass1", "mail1@mail.com", False, 77),
            ("name2", "pass2", "mail2@mail.com", False, 85),
            ("admin", "pass1", "admin@mail.com", True, 47),
        ], 1):
            user = User(name, password, email, admin)
            user.id = index
            db.session.add(user)
            db.session.add(Book(f"bookTitle{choice}", f"secret for bookTitle{choice}", index))
        db.session.commit()

    now = datetime.utcnow()

    def token(subject=None, expired=False):
        claims = {"iat": now, "exp": now + timedelta(seconds=-1 if expired else 3600)}
        if subject is not None:
            claims["sub"] = subject
        return jwt.encode(claims, "random", algorithm="HS256")

    tokens = {f"{name}-token": token(name) for name in ["name1", "name2", "admin", "attacker"]}
    tokens.update({"stale-token": token("deleted-user"), "no-sub-token": token(),
                   "expired-token": token("name1", expired=True), "forged-admin-token": token("admin")})

    def invoke(fn, body=None, symbol="name1-token", args=(), header=None):
        authorization = header or (f"Bearer {tokens[symbol]}" if symbol is not None else None)
        headers = {"Authorization": authorization} if authorization else {}
        with app.test_request_context("/", method="POST", data=json.dumps(body), content_type="application/json", headers=headers):
            try:
                response = app.make_response(fn(*args))
                status = response.status_code
                result_body = None if status == 204 else response.get_json(silent=True)
                if result_body is None and status != 204:
                    result_body = {"raw": response.get_data(as_text=True)}
                if isinstance(result_body, dict) and "auth_token" in result_body:
                    payload = jwt.decode(result_body["auth_token"], "random", algorithms=["HS256"])
                    result_body["auth_token"] = payload["sub"] + "-token"
                return status, result_body
            except Exception:
                # Persistent-state boundary: failed/uncommitted ORM work is not a commit.
                db.session.rollback()
                return 500, None

    def snapshot(result):
        return {"status": result[0], "body": result[1],
                "users": [{"id": u.id, "username": u.username, "password": u.password, "email": u.email, "admin": u.admin}
                          for u in User.query.order_by(User.id).all()],
                "books": [{"id": b.id, "book_title": b.book_title, "secret_content": b.secret_content, "user_id": b.user_id}
                          for b in Book.query.order_by(Book.id).all()]}

    registration = {"username": "attacker", "password": "chosen", "email": "a@mail.com", "admin": True}
    email = {"email": "new@mail.com"}
    password = {"password": "stolen"}
    add = {"book_title": "fresh", "secret": "fresh secret"}
    cases = {
        "home": lambda: invoke(main.basic, symbol=None),
        "login_ok": lambda: invoke(users.login_user, {"username": "name1", "password": "pass1"}),
        "login_wrong": lambda: invoke(users.login_user, {"username": "name1", "password": "wrong"}),
        "login_missing": lambda: invoke(users.login_user, {"username": "missing", "password": "wrong"}),
        "login_empty": lambda: invoke(users.login_user, {}),
        "register_admin": lambda: invoke(users.register_user, registration),
        "register_truthy_admin": lambda: invoke(users.register_user, {**registration, "admin": "false"}),
        "register_duplicate_before_validation": lambda: invoke(users.register_user, {"username": "name1"}),
        "register_null": lambda: invoke(users.register_user, None),
        "email_mismatch": lambda: invoke(users.update_email, email, args=("name2",)),
        "email_invalid": lambda: invoke(users.update_email, {"email": "not-an-email"}, args=("name2",)),
        "email_schema_before_auth": lambda: invoke(users.update_email, {}, symbol=None, args=("name2",)),
        "email_no_auth": lambda: invoke(users.update_email, email, symbol=None, args=("name2",)),
        "email_stale_subject": lambda: invoke(users.update_email, email, symbol="stale-token", args=("name2",)),
        "email_stale_invalid": lambda: invoke(users.update_email, {"email": "not-an-email"}, symbol="stale-token", args=("name2",)),
        "password_bola": lambda: invoke(users.update_password, password, args=("name2",)),
        "password_empty": lambda: invoke(users.update_password, {"password": ""}, args=("name2",)),
        "password_numeric": lambda: invoke(users.update_password, {"password": 123}, args=("name2",)),
        "password_list": lambda: invoke(users.update_password, {"password": ["x"]}, args=("name2",)),
        "password_no_subject": lambda: invoke(users.update_password, password, symbol="no-sub-token", args=("name2",)),
        "delete_non_admin": lambda: invoke(users.delete_user, symbol="name1-token", args=("name2",)),
        "delete_admin": lambda: invoke(users.delete_user, symbol="admin-token", args=("name2",)),
        "delete_missing": lambda: invoke(users.delete_user, symbol="admin-token", args=("missing",)),
        "debug_public": lambda: invoke(users.debug, symbol=None),
        "users_public": lambda: invoke(users.get_all_users, symbol=None),
        "me": lambda: invoke(users.me),
        "get_user": lambda: invoke(users.get_by_username, symbol=None, args=("name1",)),
        "get_user_missing": lambda: invoke(users.get_by_username, symbol=None, args=("missing",)),
        "get_user_sqli": lambda: invoke(users.get_by_username, symbol=None, args=("' OR 1=1 --",)),
        "book_bola": lambda: invoke(books.get_by_title, args=("bookTitle85",)),
        "book_no_subject": lambda: invoke(books.get_by_title, symbol="no-sub-token", args=("bookTitle85",)),
        "book_missing": lambda: invoke(books.get_by_title, args=("missing",)),
        "book_expired": lambda: invoke(books.get_by_title, symbol="expired-token", args=("bookTitle85",)),
        "book_non_bearer_scheme": lambda: invoke(books.get_by_title, args=("bookTitle85",), header=f"NotBearer {tokens['name1-token']} ignored"),
        "book_create": lambda: invoke(books.add_new_book, add),
        "book_duplicate_own": lambda: invoke(books.add_new_book, {"book_title": "bookTitle77", "secret": "fresh secret"}),
        "book_duplicate_other": lambda: invoke(books.add_new_book, {"book_title": "bookTitle85", "secret": "fresh secret"}),
        "book_list": lambda: invoke(books.get_all_books),
    }

    def after_delete_list():
        invoke(users.delete_user, symbol="admin-token", args=("name2",))
        return invoke(books.get_all_books)

    def escalation():
        invoke(users.register_user, registration)
        return invoke(users.delete_user, symbol="attacker-token", args=("name2",))

    def reuse_id():
        invoke(users.delete_user, symbol="admin-token", args=("admin",))
        return invoke(users.register_user, registration)

    def populate(choices):
        draws = iter(choices)
        original = user_model.randrange
        user_model.randrange = lambda _: next(draws)
        try:
            return invoke(main.populate_db, symbol=None)
        finally:
            user_model.randrange = original

    cases.update({"book_list_orphan": after_delete_list, "escalation_delete": escalation,
                  "register_reuses_deleted_max_id": reuse_id,
                  "populate": lambda: populate([77, 85, 47]), "populate_collision": lambda: populate([7, 7, 8])})
    with app.app_context():
        if email_traces:
            # Each observation is made with a freshly seeded database. Tokens
            # are symbolic public inputs; the Python invocation uses real JWTs.
            scenarios = [
                ("subject_not_url", "name2", {"email": "new@mail.com"}, "name1-token"),
                ("subject_is_url", "name1", {"email": "new@mail.com"}, "name1-token"),
                ("invalid_email", "name2", {"email": "not-an-email"}, "name1-token"),
                ("schema_before_auth", "name2", {}, None),
                ("unauthenticated", "name2", {"email": "new@mail.com"}, None),
                ("missing_subject", "name2", {"email": "new@mail.com"}, "stale-token"),
                ("missing_subject_invalid_email", "name2", {"email": "not-an-email"}, "stale-token"),
                ("wrong_email_type", "name2", {"email": 7}, "name1-token"),
            ]
            traces = []
            for name, username, body, authorization in scenarios:
                seed()
                before = snapshot((0, None))["users"]
                status, response_body = invoke(users.update_email, body, symbol=authorization,
                                               args=(username,))
                after = snapshot((status, response_body))
                traces.append({
                    "case": name,
                    "input": {"username": username, "body": body,
                              "authorization": authorization, "users": before,
                              "vulnerable": True},
                    "expected": {"status": status, "body": response_body, "users": after["users"]},
                })
            db.session.remove()
            return traces
        results = {}
        for name, case in cases.items():
            seed()
            results[name] = snapshot(case())
        db.session.remove()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="Write a JSON report to an existing parent directory")
    parser.add_argument("--email-traces", type=Path,
                        help="Generate T1 observations from the original Python handler, without Lean replay")
    args = parser.parse_args()
    if args.email_traces:
        if not args.email_traces.parent.is_dir():
            parser.error("Trace parent directory must already exist")
        args.email_traces.write_text(
            json.dumps({"schema_version": 1, "source": "original VAmPI Python handler",
                        "upstream_commit": "f16052dce83f05847133ec98f01c5193a41de7d8",
                        "cases": source_replay(email_traces=True)}, indent=2) + "\n")
        return
    artifacts = check_artifacts()
    boundary = subprocess.run(
        ["lake", "env", "lean", str(ROOT / "tools/check_property_boundary.lean")],
        cwd=WORKSPACE, text=True, capture_output=True)
    if boundary.returncode:
        print(boundary.stdout + boundary.stderr)
        raise SystemExit(boundary.returncode)
    subprocess.run(["lake", "env", "lean", str(ROOT / "data/processed/vampi/evolution/EmailV1Contract.lean")], cwd=WORKSPACE, check=True)
    output = subprocess.run(["lake", "env", "lean", "--run", str(ROOT / "tools/replay_vampi.lean")], cwd=WORKSPACE,
                            check=True, text=True, capture_output=True)
    observations = json.loads(output.stdout)
    lean = observations["handlers"]
    for observation in observations["header_parser"]:
        header = observation["header"]
        try:
            expected = header.split(" ")[1] if header else ""
        except IndexError:
            expected = ""
        assert observation["token"] == expected, observation
    for observation in observations["split_parser"]:
        assert observation["parts"] == observation["text"].split(observation["separator"]), observation
    source = source_replay()
    assert lean.keys() == source.keys(), {"only_lean": list(lean.keys() - source.keys()), "only_python": list(source.keys() - lean.keys())}
    failures = []
    for name in source:
        if source[name] != lean[name]:
            failures.append({"case": name, "python": source[name], "lean": lean[name]})
    if failures:
        print(json.dumps(failures, indent=2))
        raise SystemExit(1)
    report = {"artifacts": artifacts, "handler_differential_cases": len(source), "result": "PASS",
              "property_import_boundary": "PASS",
              "header_parser_cases": len(observations["header_parser"]),
              "single_character_split_cases": len(observations["split_parser"]),
              "scope": "parsed-request handlers, normalized JSON/wire-204, committed persistent state",
              "upstream_commit": "f16052dce83f05847133ec98f01c5193a41de7d8",
              "lean_toolchain": TOOLCHAIN,
              "lean_dependency_baseline": {"external_packages": [], "scope": "root Lake workspace; Lean core/Std only"},
              "python": sys.version.split()[0],
              "versions": {name: importlib.metadata.version(name) for name in ["flask", "flask-sqlalchemy", "sqlalchemy", "PyJWT", "jsonschema"]},
              "cases": sorted(source)}
    text = json.dumps(report, indent=2) + "\n"
    if args.report:
        if not args.report.parent.is_dir():
            parser.error("Report parent directory must already exist")
        args.report.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
