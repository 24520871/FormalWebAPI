"""Guest-only execution of unchanged VAmPI source on a real Flask/SQLite stack.

The worker is trusted adapter code. The target source is never imported on the
host, and its responses are never made available inside a candidate workspace.
"""
from __future__ import annotations

import ast
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
import importlib
import importlib.metadata
import io
import json
from pathlib import Path
import re
import sys
import types
from urllib.parse import quote


def execute(case):
    root = Path.cwd()
    sys.dont_write_bytecode = True
    for wheel in sorted((root/"wheels").glob("*.whl")):
        sys.path.insert(0,str(wheel))
    from flask import Flask, request
    from flask_sqlalchemy import SQLAlchemy
    import jwt
    import jsonschema

    app = Flask("srcfa-original-vampi")
    app.config.update(SECRET_KEY="srcfa-synthetic-fixture-key", SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, TESTING=True)
    db = SQLAlchemy(app)
    config = types.ModuleType("config")
    config.db, config.vuln_app = db, types.SimpleNamespace(app=app)
    bootstrap = types.ModuleType("app")
    bootstrap.vuln, bootstrap.alive = case["mode"],60
    sys.modules.update(config=config, app=bootstrap)
    sys.path.insert(0,str(root/"source"))
    User = importlib.import_module("models.user_model").User
    Book = importlib.import_module("models.books_model").Book
    users = importlib.import_module("api_views.users")
    user_model = importlib.import_module("models.user_model")
    module = importlib.import_module(case["entry"]["operation_id"].rsplit(".",1)[0])
    function = getattr(module,case["entry"]["function"])

    now = datetime.now(timezone.utc)
    claims = {"iat":now,"exp":now+timedelta(seconds=-30 if case["auth"]=="expired" else 3600)}
    subject = {"owner":"name1","other":"name2","admin":"admin","stale":"deleted-user",
               "expired":"name1","weird_scheme":"name1"}.get(case["auth"])
    if subject is not None:
        claims["sub"] = subject
    token = jwt.encode(claims,app.config["SECRET_KEY"],algorithm="HS256")
    header = None if case["auth"]=="missing" else "Bearer invalid-token" if case["auth"]=="invalid" else (
        "NotBearer "+token+" ignored" if case["auth"]=="weird_scheme" else "Bearer "+token)
    auth = users.token_validator(header)
    auth = {k:v for k,v in auth.items() if k not in {"iat","exp"}}

    schema_names = {"auth_login":"login_user_schema", "auth_register":"register_user_schema",
                    "book_create":"add_book_schema", "user_update_email":"update_email_schema"}
    schema_error = None
    if case["endpoint"] in schema_names:
        schema = getattr(importlib.import_module("api_views.json_schemas"),schema_names[case["endpoint"]])
        try:
            jsonschema.validate(case["body"],schema)
        except jsonschema.exceptions.ValidationError as error:
            schema_error = error.message
    email_matches = False
    if case["endpoint"]=="user_update_email" and schema_error is None:
        tree = ast.parse((root/"source/api_views/users.py").read_text())
        target = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="update_email")
        patterns=[]
        for node in ast.walk(target):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=="search":
                pattern=node.args[0]
                if isinstance(pattern,ast.Constant):
                    patterns.insert(0,pattern.value)
                else:
                    assigned=next(n.value for n in ast.walk(target) if isinstance(n,ast.Assign)
                                  and any(isinstance(t,ast.Name) and t.id==pattern.id for t in n.targets))
                    patterns.append(ast.literal_eval(assigned))
        if len(patterns)!=2:
            raise ValueError("unsupported regex source structure")
        email_matches = re.search(patterns[0 if case["mode"] else 1],case["body"]["email"]) is not None

    arcs, lines, raised = set(),set(),set()
    previous = None
    filename = str((root/"source"/case["entry"]["source"].split("VAmPI/",1)[1]).resolve())
    def trace(frame,event,arg):
        nonlocal previous
        if frame.f_code.co_filename==filename and frame.f_code.co_name==function.__name__:
            if event=="line":
                if previous is not None:
                    arcs.add((previous,frame.f_lineno))
                previous=frame.f_lineno
                lines.add(previous)
            elif event=="return":
                if previous is not None:
                    arcs.add((previous,-1))
                previous=None
            elif event=="exception":
                raised.add((frame.f_lineno,arg[0].__name__))
        return trace

    def snapshot():
        return {"users":[{"id":u.id,"username":u.username,"password":u.password,"email":u.email,"admin":u.admin}
                         for u in User.query.order_by(User.id).all()],
                "books":[{"id":b.id,"book_title":b.book_title,"secret_content":b.secret_content,"user_id":b.user_id}
                         for b in Book.query.order_by(Book.id).all()]}

    observation={}
    def route(**kwargs):
        try:
            sys.settrace(trace)
            arguments = [kwargs[p] for p in re.findall(r"\{([^}]+)\}",case["entry"]["path"])]
            result = function(*arguments)
            sys.settrace(None)
            response = app.make_response(result)
            if response.status_code==204:
                body,body_kind=None,"empty"
            else:
                raw=response.get_data(as_text=True)
                try:
                    body=json.loads(raw)
                    body_kind="json"
                except (ValueError,TypeError):
                    body,body_kind=raw,"text"
            if case["endpoint"]=="auth_login" and isinstance(body,dict) and "auth_token" in body:
                decoded=jwt.decode(body["auth_token"],app.config["SECRET_KEY"],algorithms=["HS256"])
                body["auth_token"]=decoded["sub"]+"-token"
            observation.update(status=response.status_code,body=body,body_kind=body_kind,
                               headers={"Content-Type":response.headers["Content-Type"]},exception=None)
            return response
        except Exception as error:
            sys.settrace(None)
            db.session.rollback()
            observation.update(status=None,body=None,body_kind="exception",headers={},exception=type(error).__name__)
            return "",500
        finally:
            sys.settrace(None)

    path = re.sub(r"\{([^}]+)\}",r"<\1>",case["entry"]["path"])
    app.add_url_rule(path,"target",route,methods=[case["entry"]["method"]])
    with app.app_context():
        db.create_all()
        for row in case["state"]["users"]:
            user=User(row["username"],row["password"],row["email"],row["admin"])
            user.id=row["id"]
            db.session.add(user)
        db.session.flush()
        for row in case["state"]["books"]:
            book=Book(row["book_title"],row["secret_content"],row["user_id"])
            book.id=row["id"]
            db.session.add(book)
        db.session.commit()
        before=snapshot()
        draws=iter(case["draws"])
        user_model.randrange=lambda _:next(draws)
        url=re.sub(r"\{[^}]+\}",lambda _:quote(case["target"],safe=""),case["entry"]["path"])
        with app.test_client() as client:
            client.open(url,method=case["entry"]["method"],data=json.dumps(case["body"]),
                        content_type="application/json",headers={"Authorization":header} if header else {})
        if not observation:
            raise ValueError("request did not reach the pinned handler")
        observation["state"]=snapshot()
        db.session.remove()
    return {"case_id":case["case_id"], "request":{"body":case["body"],"target":case["target"],
            "vulnerable":bool(case["mode"]),"auth":auth,"schemaError":schema_error,
            "emailMatches":email_matches,"draws":case["draws"]}, "before":before,"outcome":observation,
            "trace":{"arcs":sorted(arcs),"lines":sorted(lines),"exceptions":sorted(raised)},
            "versions":{n:importlib.metadata.version(n) for n in ("Flask","Flask-SQLAlchemy","SQLAlchemy","PyJWT","jsonschema","MarkupSafe")},
            "python":sys.version.split()[0]}


if __name__=="__main__":
    try:
        data=json.loads(Path("Input.json").read_text())
        captured=io.StringIO()
        with redirect_stdout(captured),redirect_stderr(captured):
            result=execute(data)
        print(json.dumps({"ok":True,"result":result},ensure_ascii=False,separators=(",",":")))
    except Exception as error:
        print(json.dumps({"ok":False,"error":type(error).__name__,"detail":str(error)[:2000]},ensure_ascii=False))
