"""Generate VAmPI fuzz cases with Hypothesis, seeded, into inputs/fuzz.jsonl (the shared input format).

Each case is a random database (users, books, including books of deleted users) plus a random request:
names and titles taken from that database or odd strings (quotes, SQL, unicode), tokens valid / expired /
wrongly signed / of a missing user, and JSON bodies with missing or wrongly typed fields.
Same seed + same Hypothesis version (see requirements.txt) -> same file.

    python fuzz.py [--per-endpoint 100] [--seed 0]
"""
from __future__ import annotations

import argparse
import json

from hypothesis import HealthCheck, Phase, given, seed, settings, strategies as st

from inputs import HERE, jwt_auth, write

TEXT = st.text(st.characters(codec="utf-8"), max_size=10)
ASCII = st.text(st.characters(min_codepoint=32, max_codepoint=126), max_size=10)
ODD = ["", " ", "'", "x' OR '1'='1", "a'b", "o'neil", "a:b", "é", "名前", "ADMIN", "name1 ", "%", "..", "a/b"]
NAMES = ["name1", "name2", "admin", "alice", "bob"] + ODD
TITLES = ["bookTitle77", "bookTitle85", "mine", "book99"] + ODD
EMAILS = ["mail1@mail.com", "new@mail.com", "a.b-c@x-y.museum", "a@b.c", "newmail.com", "@x.com", "a@b..com", ""]
SCALARS = st.one_of(st.none(), st.booleans(), st.integers(-3, 3), TEXT)
ANY_JSON = st.one_of(SCALARS, st.lists(SCALARS, max_size=2), st.dictionaries(ASCII, SCALARS, max_size=1))


def weighted(*options):
    """(weight, strategy) pairs. st.one_of ignores repeats, so weights go through sampled_from."""
    return st.sampled_from([s for w, s in options for _ in range(w)]).flatmap(lambda s: s)


def pick(pool, extra=TEXT):
    """Mostly a known value, sometimes anything."""
    return weighted((2, st.sampled_from(pool)), (1, extra))


@st.composite
def fixtures(draw):
    names = draw(st.lists(pick(NAMES), max_size=4, unique=True))
    user_ids = draw(st.lists(st.integers(1, 9), min_size=len(names), max_size=len(names), unique=True))
    users = [{"id": i, "username": n, "password": draw(pick(["pass1", "pass2", "p"])),
              "email": draw(pick(EMAILS)), "admin": draw(st.booleans())} for i, n in zip(sorted(user_ids), names)]
    titles = draw(st.lists(pick(TITLES), max_size=4, unique=True))
    book_ids = draw(st.lists(st.integers(1, 9), min_size=len(titles), max_size=len(titles), unique=True))
    owners = [u["id"] for u in users] + [99]          # 99: a deleted user, whose books remain
    books = [{"id": i, "book_title": t, "secret_content": draw(pick(["s", "secret"])),
              "user_id": draw(st.sampled_from(owners))} for i, t in zip(sorted(book_ids), titles)]
    return {"users": users, "books": books}


def known(fixture, table, column, pool):
    present = [row[column] for row in fixture[table]]
    return weighted((1, st.sampled_from(present)), (1, pick(pool))) if present else pick(pool)


def auths(fixture):
    subject = st.one_of(known(fixture, "users", "username", ["ghost"]), st.none())
    token = st.builds(
        jwt_auth, subject,
        key=st.sampled_from(["random", "random", "random", "wrong-key-that-is-long-enough-000"]),
        alg=st.sampled_from(["HS256", "HS256", "HS256", "HS512"]),
        iat=st.sampled_from([-10, -10, 3600, None]), exp=st.sampled_from([3600, 3600, -3600, None]),
        nbf=st.sampled_from([None, None, None, 3600]), error=st.sampled_from([None, None, None, "custom failure"]),
        scheme=st.sampled_from(["Bearer"] * 8 + ["Token", ""]))
    raw = st.builds(lambda text: {"raw": text}, st.one_of(st.sampled_from(["", "abc", "Bearer", "Bearer ",
                                                                             "Bearer garbage", "Bearer a b"]), ASCII))
    # connexion itself rejects a missing / non-"Bearer x" header, so most draws are well-formed tokens
    return weighted((8, token), (1, raw), (1, st.none()))


def bodies(fields: dict, extra: dict | None = None):
    """An object with each field present as a likely string, absent, or any JSON; sometimes not an object."""
    def field(pool):   # connexion rejects non-string fields before the handler, so keep them rare
        return weighted((9, pick(pool)), (1, ANY_JSON))

    keys = {**fields, **(extra or {})}
    present = st.fixed_dictionaries({k: field(pool) for k, pool in fields.items()},
                                    optional={k: field(pool) for k, pool in (extra or {}).items()})
    partial = st.fixed_dictionaries({}, optional={k: field(pool) for k, pool in keys.items()})
    return weighted((6, present), (3, partial), (1, ANY_JSON))


ENDPOINTS = {
    "home": ("GET", "/", None), "user_list": ("GET", "/users/v1", None),
    "user_debug": ("GET", "/users/v1/_debug", None), "book_list": ("GET", "/books/v1", None),
    "database_populate": ("GET", "/createdb", None),
    "auth_register": ("POST", "/users/v1/register", None), "auth_login": ("POST", "/users/v1/login", None),
    "user_me": ("GET", "/me", None), "user_get_details": ("GET", "/users/v1/{}", "username"),
    "user_delete": ("DELETE", "/users/v1/{}", "username"),
    "user_update_email": ("PUT", "/users/v1/{}/email", "username"),
    "user_update_password": ("PUT", "/users/v1/{}/password", "username"),
    "book_create": ("POST", "/books/v1", None), "book_get_details": ("GET", "/books/v1/{}", "title"),
}
NEEDS_AUTH = {"user_me", "user_delete", "user_update_email", "user_update_password", "book_create", "book_get_details"}


@st.composite
def cases(draw, endpoint: str):
    method, path, param = ENDPOINTS[endpoint]
    fixture = draw(fixtures())
    case = {"api": "vampi", "endpoint": endpoint, "method": method, "path": path, "fixture": fixture}
    if param == "username":
        case["params"] = [draw(known(fixture, "users", "username", NAMES + ["ghost"]))]
    elif param == "title":
        case["params"] = [draw(known(fixture, "books", "book_title", TITLES))]
    if endpoint in NEEDS_AUTH:
        case["auth"] = draw(auths(fixture))
    users = [u["username"] for u in fixture["users"]] or NAMES
    if endpoint == "auth_register":
        case["body"] = draw(bodies({"username": NAMES + users, "password": ["p"], "email": EMAILS},
                                   {"admin": ["", "no", "yes"]}))
    elif endpoint == "auth_login":
        case["body"] = draw(bodies({"username": NAMES + users, "password": ["pass1", "pass2", "p"]}))
    elif endpoint == "user_update_email":
        case["body"] = draw(bodies({"email": EMAILS}))
    elif endpoint == "user_update_password":
        case["body"] = draw(bodies({"password": ["n3w", ""]}))
    elif endpoint == "book_create":
        titles = [b["book_title"] for b in fixture["books"]] or TITLES
        case["body"] = draw(bodies({"book_title": TITLES + titles, "secret": ["s"]}))
    elif endpoint == "database_populate":
        case["choices"] = draw(st.lists(st.integers(0, 6), min_size=3, max_size=3))   # small range: collisions
    return case


def collect(endpoint: str, count: int, seed_value: int) -> list[dict]:
    found: dict[str, dict] = {}

    @seed(seed_value)
    @settings(max_examples=count, database=None, deadline=None, phases=[Phase.generate],
              suppress_health_check=list(HealthCheck))
    @given(cases(endpoint))
    def record(case):
        found.setdefault(json.dumps(case, sort_keys=True, ensure_ascii=False), case)

    record()
    out = list(found.values())
    for index, case in enumerate(out):
        case["name"] = f"{endpoint}/{index:04d}"
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--per-endpoint", type=int, default=100)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", default=str(HERE / "inputs/fuzz.jsonl"))
    args = parser.parse_args()
    generated = []
    for endpoint in ENDPOINTS:
        batch = collect(endpoint, args.per_endpoint, args.seed)
        print(f"{endpoint:22} {len(batch)} distinct cases")
        generated += batch
    from pathlib import Path
    write(Path(args.out), generated)
    print(f"{args.out}: {len(generated)} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
