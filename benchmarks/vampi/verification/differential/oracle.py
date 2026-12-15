"""The reference side: the real VAmPI app, plus what its libraries answer for one request."""
from __future__ import annotations

import json
import logging
import os
import random
import re
import runpy
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

VAMPI = Path(__file__).resolve().parents[2] / "data/raw/vampi/VAmPI"
SECRET = "random"
LIFETIME = 60
# Copied from api_views/users.py (vulnerable branch); `check_sources` fails if the app no longer has them.
EMAIL_REGEX = (r"^([0-9a-zA-Z]([-.\w]*[0-9a-zA-Z])*@{1}([0-9a-zA-Z][-\w]*[0-9a-zA-Z]\.)+[a-zA-Z]{2,9})$")
SQL_QUERY = "SELECT * FROM users WHERE username = '{}'"
# endpoint -> the view function connexion calls (to tell whether a request reached the handler)
HANDLERS = {
    "home": "basic", "database_populate": "populate_db", "user_list": "get_all_users", "user_debug": "debug",
    "book_list": "get_all_books", "auth_register": "register_user", "auth_login": "login_user", "user_me": "me",
    "user_get_details": "get_by_username", "user_delete": "delete_user", "user_update_email": "update_email",
    "user_update_password": "update_password", "book_create": "add_new_book", "book_get_details": "get_by_title",
}


def check_sources() -> None:
    users = (VAMPI / "api_views/users.py").read_text(encoding="utf-8")
    model = (VAMPI / "models/user_model.py").read_text(encoding="utf-8")
    if EMAIL_REGEX not in users or SQL_QUERY.format("{username}") not in model:
        raise SystemExit("VAmPI source changed: update EMAIL_REGEX / SQL_QUERY in oracle.py")


class App:
    """One loaded copy of VAmPI (in a temp directory, so its SQLite file never touches the repo)."""

    def __init__(self):
        check_sources()
        os.environ.update(vulnerable="1", tokentimetolive=str(LIFETIME))
        self.root = Path(tempfile.mkdtemp(prefix="vampi-diff-"))
        shutil.copytree(VAMPI, self.root / "app", ignore=shutil.ignore_patterns("*.db", "__pycache__"))
        sys.path.insert(0, str(self.root / "app"))
        sys.dont_write_bytecode = True
        globals_ = runpy.run_path(str(self.root / "app/app.py"), run_name="__vampi__")
        self.connexion = globals_["vuln_app"]
        self.flask = self.connexion.app
        self.flask.logger.disabled = True
        logging.disable(logging.CRITICAL)   # connexion logs every rejected body
        from config import db
        self.db = db
        with self.flask.app_context():
            db.create_all()
        self.database = self.root / "app/database/database.db"
        self.client = self.flask.test_client()

    def tables(self):
        return self.db.metadata.sorted_tables

    def load(self, fixture: dict) -> None:
        """Replace the whole database by the fixture (rows use the real column names)."""
        with self.flask.app_context():
            self.db.drop_all()
            self.db.create_all()
            self.db.engine.dispose()
        connection = sqlite3.connect(self.database)
        with connection:
            for table in self.tables():
                rows = fixture.get(table.name, [])
                columns = [c.name for c in table.columns]
                connection.executemany(
                    f"INSERT INTO {table.name} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                    [tuple(row.get(c) for c in columns) for row in rows])
        connection.close()

    def dump(self) -> dict:
        connection = sqlite3.connect(self.database)
        out = {}
        for table in self.tables():
            columns = [c.name for c in table.columns]
            booleans = {c.name for c in table.columns if c.type.python_type is bool}
            out[table.name] = [{c: (bool(v) if c in booleans and v is not None else v) for c, v in zip(columns, row)}
                               for row in connection.execute(f"SELECT {', '.join(columns)} FROM {table.name} ORDER BY id")]
        connection.close()
        return out

    def request(self, case: dict) -> dict:
        """Run one case. `reached` is False when connexion answered before the handler ran."""
        self.load(case["fixture"])
        choices = list(case.get("choices") or [])
        if choices:
            import models.user_model as user_model
            user_model.randrange = lambda _n: choices.pop(0) if choices else random.randrange(_n)
        path = case["path"].format(*[quote(p, safe="") for p in case.get("params", [])])
        headers = {} if case.get("authorization") is None else {"Authorization": case["authorization"]}
        options = {"json": case["body"]} if "body" in case else {}
        reached = []

        def profile(frame, event, _arg):
            code = frame.f_code
            if event == "call" and "api_views" in code.co_filename and code.co_name == HANDLERS[case["endpoint"]]:
                reached.append(True)

        sys.setprofile(profile)
        try:
            response = self.client.open(path, method=case["method"], headers=headers, **options)
        finally:
            sys.setprofile(None)
        return {"status": response.status_code, "text": response.get_data(as_text=True),
                "reached": bool(reached), "state": self.dump()}


def observe(app: App, case: dict) -> dict:
    """What the Python libraries answer for this case's inputs; becomes the Lean `Environment`."""
    import jsonschema
    import jwt
    from api_views import json_schemas
    from sqlalchemy.sql import text

    facts: dict = {"jwt": {}, "regex": {}, "sql": {}, "schema": [], "bind": []}
    # How SQLite binds a non-string JSON value given where a string is expected (CAST of the bound parameter).
    if isinstance(case.get("body"), dict):
        for value in case["body"].values():
            if value is None or isinstance(value, str) or any(json.dumps(value) == json.dumps(v[0]) for v in facts["bind"]):
                continue
            try:
                facts["bind"].append((value, ("ok", sqlite3.connect(":memory:").execute(
                    "SELECT CAST(? AS TEXT)", (value,)).fetchone()[0])))
            except (sqlite3.Error, ValueError, TypeError, OverflowError):
                facts["bind"].append((value, ("error",)))
    header = case.get("authorization")
    parts = (header or "").split(" ")
    if len(parts) > 1 and parts[1]:
        try:
            claims = jwt.decode(parts[1], SECRET, algorithms=["HS256"],
                                options={"verify_exp": False, "verify_iat": False, "verify_nbf": False})
            facts["jwt"][parts[1]] = claims
        except jwt.InvalidTokenError:
            pass
    body = case.get("body")
    if isinstance(body, dict) and isinstance(body.get("email"), str):
        facts["regex"][body["email"]] = bool(re.search(EMAIL_REGEX, body["email"]))
    if "body" in case:
        for name, schema in (("register", json_schemas.register_user_schema),
                             ("login", json_schemas.login_user_schema),
                             ("updateEmail", json_schemas.update_email_schema),
                             ("addBook", json_schemas.add_book_schema)):
            try:
                jsonschema.validate(body, schema)
            except jsonschema.exceptions.ValidationError as error:
                facts["schema"].append((name, error.message))
    if case["endpoint"] == "user_get_details":
        query = SQL_QUERY.format(case["params"][0])
        app.load(case["fixture"])
        with app.flask.app_context():
            try:
                row = app.db.session.execute(text(query)).fetchone()
                facts["sql"][query] = ("row", str(row[1]), str(row[3])) if row else ("noRow",)
            except Exception:
                facts["sql"][query] = ("exception",)
    return facts


def decode_issued_token(text: str) -> str:
    """Replace a login response's time-dependent token by its claims, in the form the Lean side emits."""
    import jwt
    try:
        payload = json.loads(text)
        claims = jwt.decode(payload["auth_token"], SECRET, algorithms=["HS256"], options={"verify_exp": False})
    except (ValueError, KeyError, TypeError, jwt.InvalidTokenError):
        return text
    payload["auth_token"] = f"JWT|{claims['sub']}|{claims['exp'] - claims['iat']}|HS256|{SECRET}"
    return json.dumps(payload)
