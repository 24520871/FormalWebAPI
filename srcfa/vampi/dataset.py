"""Read-only source dataset and deterministic public request/state corpus."""
from __future__ import annotations

import ast
from copy import deepcopy
from dataclasses import dataclass
import random
import re
import warnings

from ..config import ROOT
from ..serialization import safe_read, parse_json, canonical_bytes, digest

BASE = "benchmarks/vampi"
RAW = BASE + "/data/raw/vampi/VAmPI"
SOURCE_FILES = ("api_views/__init__.py", "api_views/users.py", "api_views/books.py", "api_views/main.py",
                "api_views/json_schemas.py", "models/__init__.py", "models/user_model.py", "models/books_model.py",
                "config.py", "app.py")
ABSTRACTIONS = {
    "boundary": "Original parsed-request handler mounted on Flask test client; Connexion middleware excluded",
    "database": "SQLite in-memory, fresh process and fixture reset per case; rows ordered by primary key in state projection",
    "state": "All persisted user/book columns, including passwords/secrets; SQLite signed-64-bit IDs; unique usernames/titles",
    "authentication": "Actual source token_validator preprocessed as request.auth; JWT iat/exp omitted from this principal projection",
    "schema": "Actual source JSON-schema validation preprocessed as request.schemaError; handler must preserve validation order",
    "regex": "Actual source email regex result preprocessed as request.emailMatches; regex runtime/DoS cost excluded",
    "tokens": "Successful login token verified with pinned HS256 key and normalized to <subject>-token; token bytes/time claims excluded",
    "exceptions": "Uncaught Python exception class compared separately; rollback uncommitted DB work; exception message/Flask error HTML excluded",
    "headers": "Content-Type compared exactly for normal responses; wire 204 suppresses body",
    "randomness": "Population draws fixed in request.draws; database collision/committed partial updates observable",
    "coverage": "Original handler if-statement arcs, including return exits; short-circuit internals/dependency branches excluded",
    "evaluation": "Public fixed and seeded adaptive development cases; no held-out split or universal equivalence claim",
}


@dataclass(frozen=True)
class Endpoint:
    name: str
    entry: dict
    sources: dict[str, bytes]
    handler: str
    branches: tuple[dict, ...]
    identity: str


def branch_inventory(node):
    branches = []
    def visit(nodes, following=(-1,-1)):
        for index, item in enumerate(nodes):
            successor = (nodes[index+1].lineno,nodes[index+1].end_lineno) if index+1 < len(nodes) else following
            if isinstance(item, ast.If):
                for direction, target in (("true", (item.body[0].lineno,item.body[-1].end_lineno)),
                                          ("false", (item.orelse[0].lineno,item.orelse[-1].end_lineno) if item.orelse else successor)):
                    branches.append({"id": f"if-{item.lineno}-{direction}", "line": item.lineno,
                                     "condition_end":item.test.end_lineno,"successor":target[0],
                                     "successor_end":target[1],"direction": direction})
                visit(item.body, successor)
                visit(item.orelse, successor)
            elif isinstance(item, ast.Try):
                visit(item.body, successor)
                for handler in item.handlers:
                    visit(handler.body, successor)
                visit(item.orelse, successor)
                visit(item.finalbody, successor)
    visit(node.body)
    return tuple(branches)


def load_endpoints(config):
    manifest = parse_json(safe_read(ROOT, config.vampi.manifest))
    if not re.fullmatch(r"[0-9a-f]{40}", manifest.get("upstream_commit", "")):
        raise ValueError("dataset requires a pinned upstream commit")
    sources = {name: safe_read(ROOT, RAW + "/" + name) for name in SOURCE_FILES}
    selected, known = [], set()
    for entry in manifest["endpoints"]:
        name = entry["endpoint"]
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name in known:
            raise ValueError("invalid or duplicate endpoint identifier")
        known.add(name)
        if config.vampi.endpoints and name not in config.vampi.endpoints:
            continue
        relative = entry["source"].removeprefix("data/raw/vampi/VAmPI/")
        source = sources[relative].decode("utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",SyntaxWarning)
            tree = ast.parse(source)
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == entry["function"])
        extracted = safe_read(ROOT, f"{BASE}/data/processed/vampi/endpoints/{name}/handler.py")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",SyntaxWarning)
            extracted_tree = ast.parse(extracted)
        target = next(n for n in extracted_tree.body if isinstance(n, ast.FunctionDef) and n.name == function.name)
        if ast.dump(function, include_attributes=False) != ast.dump(target, include_attributes=False):
            raise ValueError("extracted handler differs from original pinned source")
        if entry["upstream_commit"] != manifest["upstream_commit"]:
            raise ValueError("inconsistent source provenance")
        identity = digest(canonical_bytes({"entry": entry, "sources": {k: digest(v) for k,v in sources.items()},
                                           "abstractions": ABSTRACTIONS}))
        selected.append(Endpoint(name, entry, sources, ast.get_source_segment(source, function), branch_inventory(function), identity))
    if set(config.vampi.endpoints) - known or not selected:
        raise ValueError("unknown or empty VAmPI endpoint selection")
    return selected


def initial_state():
    return {"users": [
        {"id": i, "username": name, "password": password, "email": email, "admin": admin}
        for i, (name,password,email,admin) in enumerate([
            ("name1","pass1","mail1@mail.com",False), ("name2","pass2","mail2@mail.com",False),
            ("admin","pass1","admin@mail.com",True)],1)],
        "books": [{"id":i,"book_title":"bookTitle"+str(choice),"secret_content":"secret for bookTitle"+str(choice),"user_id":i}
                  for i,choice in enumerate((77,85,47),1)]}


def corpus(endpoint, config, *, adaptive=False, excluded=()):
    name = endpoint.name
    payloads = {
        "auth_login": {"username":"name1","password":"pass1"},
        "auth_register": {"username":"attacker","password":"chosen","email":"a@mail.com","admin":True},
        "user_update_email": {"email":"new@mail.com"}, "user_update_password":{"password":"stolen"},
        "book_create":{"book_title":"fresh","secret":"fresh secret"},
    }
    base = {"endpoint":name,"entry":endpoint.entry,"mode":1,"target":"bookTitle85" if name=="book_get_details" else "name2",
            "body":payloads.get(name),"auth":"owner","state":initial_state(),"draws":[77,85,47]}
    variants = [{}]
    if name in {"auth_login","auth_register","user_update_email","user_update_password","book_create"}:
        variants += [{"body":value} for value in ({},None,[],False,123)]
    variants += [{"auth":a} for a in ("missing","expired","invalid","nosub","stale","admin","other","weird_scheme")]
    variants += [{"target":value} for value in ("missing","name1","name2","' OR 1=1 --","Sách 雪")]
    if name=="auth_login":
        variants += [{"body":{"username":u,"password":p}} for u,p in (("name1","wrong"),("missing","wrong"))]
    if name=="auth_register":
        variants += [{"body":{"username":"name1"}}, {"body":{**payloads[name],"admin":"false"}}]
    if name=="user_update_email":
        variants += [{"body":{"email":e}} for e in ("not-an-email","A@EXAMPLE.COM","aa@bb.co","")]
        variants += [{"body":{},"auth":"missing"}, {"body":{"email":"bad"},"auth":"stale"}]
    if name=="user_update_password":
        variants += [{"body":{"password":v}} for v in ("",123,["x"],False)]
    if name=="book_create":
        variants += [{"body":{"book_title":title,"secret":"fresh secret"}} for title in ("bookTitle77","bookTitle85")]
    if name=="database_populate":
        variants += [{"draws":[7,7,8]}]
    # Explicit public boundary scenarios precede random mutations. In particular
    # both secure-mode successful ownership and vulnerable cross-owner reads
    # must be exercised, rather than filling the budget with missing titles.
    priority={
        "book_get_details":[{}, {"target":"bookTitle77"},{"target":"missing"},{"auth":"missing"},
                            {"auth":"nosub"},{"auth":"stale"},{"auth":"other"},{"auth":"expired"}],
        "book_create":[{}, {"body":{}},{"auth":"missing"},{"auth":"nosub"},{"auth":"stale"},
                       {"body":{"book_title":"bookTitle77","secret":"x"}},
                       {"body":{"book_title":"bookTitle85","secret":"x"}}],
        "user_update_email":[{}, {"body":{"email":"bad"}},{"body":{}},{"auth":"missing"},
                             {"auth":"nosub"},{"auth":"stale"},{"body":{"email":"bad"},"auth":"stale"},
                             {"body":{"email":"A@EXAMPLE.COM"}},{"body":{},"auth":"missing"}],
        "user_update_password":[{}, {"body":{"password":""}},{"body":{}},{"auth":"missing"},
                                {"auth":"nosub"},{"auth":"stale"},{"target":"missing"},
                                {"body":{"password":123}},{"body":{"password":["x"]}},{"body":None}],
        "user_delete":[{}, {"auth":"admin"},{"auth":"admin","target":"missing"},{"auth":"missing"},
                       {"auth":"nosub"},{"auth":"stale"}],
        "auth_login":[{}, {"body":{"username":"name1","password":"wrong"}},
                      {"body":{"username":"missing","password":"wrong"}},{"body":{}},{"body":None}],
        "auth_register":[{}, {"body":{"username":"name1"}},{"body":{}},{"body":None},
                         {"body":{**payloads.get(name,{}),"admin":"false"}}],
        "database_populate":[{}, {"draws":[7,7,8]}],
        "user_get_details":[{}, {"target":"missing"},{"target":"' OR 1=1 --"},{"target":"name1"}],
    }.get(name,[{}])
    variants=priority+variants[1:]
    rng = random.Random(config.seed + (1_000_003 if adaptive else 0))
    planned = config.verifier.adaptive_case_budget if adaptive else config.verifier.fixed_dev_cases
    if not planned:
        return ()
    results, seen = [], set(excluded)
    for index in range(max(planned*50,100)):
        mode = config.vampi.modes[index % len(config.vampi.modes)]
        case = deepcopy(base)
        if not adaptive and index < len(variants)*len(config.vampi.modes):
            case.update(deepcopy(variants[index//len(config.vampi.modes)]))
        else:
            case.update(deepcopy(rng.choice(variants)))
            # Distinct deterministic pre-states, without changing the original source.
            case["state"]["users"][0]["email"] = f"seed{rng.randrange(10**12)}@mail.com"
            case["state"]["books"][1]["secret_content"] = rng.choice(["secret 雪","", "line\nsecret"])+str(rng.randrange(10**12))
        case["mode"] = mode
        identity = digest(canonical_bytes(case))
        if identity in seen:
            continue
        seen.add(identity)
        case["case_id"] = "vampi-"+identity[7:31]
        results.append(case)
        if len(results)==planned:
            break
    if len(results)!=planned:
        raise ValueError("failed to fill disjoint admissible corpus")
    return tuple(results)


def case_key(case):
    return digest(canonical_bytes({k:v for k,v in case.items() if k!="case_id"}))
