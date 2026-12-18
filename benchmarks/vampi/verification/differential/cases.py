"""Hand-written VAmPI cases. Writes inputs/dev/handwritten.jsonl.

DEV SET: written after the author had read the model translations, so it is biased toward their bugs.
Use it to develop the verifier only; never to score a translation (scored inputs live in inputs/frozen).
"""
from __future__ import annotations

from inputs import DEV, jwt_auth, write
from routes import endpoints, path_params


def user(i, name, password, email, admin=False):
    return {"id": i, "username": name, "password": password, "email": email, "admin": admin}


def book(i, title, secret, owner):
    return {"id": i, "book_title": title, "secret_content": secret, "user_id": owner}


# The users of VAmPI's own `/createdb` (init_db_users); book numbers are its random draws, fixed here.
STANDARD = {
    "users": [user(1, "name1", "pass1", "mail1@mail.com"), user(2, "name2", "pass2", "mail2@mail.com"),
              user(3, "admin", "pass1", "admin@mail.com", True)],
    "books": [book(1, "bookTitle77", "secret for bookTitle77", 1), book(2, "bookTitle85", "secret for bookTitle85", 2),
              book(3, "bookTitle47", "secret for bookTitle47", 3)],
}
EMPTY = {"users": [], "books": []}
# Books whose owner was deleted (reachable: deleting a user keeps their books) or never set (not reachable).
ORPHANS = {"users": STANDARD["users"],
           "books": [book(1, "orphan", "s1", 99), book(2, "nobody", "s2", None)]}

NAME1, ADMIN, GHOST = jwt_auth("name1"), jwt_auth("admin"), jwt_auth("ghost")
AUTH_VARIANTS = [
    ("no header", None), ("empty header", {"raw": ""}), ("no space", {"raw": "abc"}),
    ("garbage", {"raw": "Bearer garbage"}), ("wrong key", jwt_auth(key="other-key-that-is-long-enough-0000")),
    ("HS512", jwt_auth(alg="HS512")), ("expired", jwt_auth(exp=-3600)), ("error claim", jwt_auth(error="custom failure")),
    ("other scheme", jwt_auth(scheme="Token")),
]


def build() -> list[dict]:
    cases: list[dict] = []

    def add(endpoint, name, method, _path, fixture=STANDARD, params=(), **rest):
        route = endpoints()[endpoint]
        cases.append({"endpoint": endpoint, "name": f"{endpoint}/{name}", "method": route["method"],
                      "path": route["path"], "params": dict(zip(path_params(route["path"]), params)),
                      "fixture": fixture, **rest})

    add("home", "home", "GET", "/")
    for label, fixture in (("standard", STANDARD), ("empty", EMPTY), ("orphans", ORPHANS)):
        add("user_list", label, "GET", "/users/v1", fixture)
        add("user_debug", label, "GET", "/users/v1/_debug", fixture)
        add("book_list", label, "GET", "/books/v1", fixture)
    for label, choices, fixture in (("fresh", [77, 85, 47], EMPTY), ("over data", [1, 2, 3], STANDARD),
                                    ("collision 1-2", [5, 5, 7], EMPTY), ("collision 2-3", [8, 9, 9], EMPTY)):
        add("database_populate", label, "GET", "/createdb", fixture, choices=choices)

    def reg(name, body, fixture=STANDARD):
        add("auth_register", name, "POST", "/users/v1/register", fixture, body=body)
    reg("new user", {"username": "u9", "password": "p", "email": "u9@mail.com"})
    reg("admin flag true", {"username": "u9", "password": "p", "email": "e", "admin": True})
    reg("admin flag string", {"username": "u9", "password": "p", "email": "e", "admin": "no"})
    reg("admin flag zero", {"username": "u9", "password": "p", "email": "e", "admin": 0})
    reg("existing user", {"username": "name1", "password": "p", "email": "e"})
    reg("existing user, incomplete", {"username": "name1"})
    reg("missing email", {"username": "u9", "password": "p"})
    reg("empty object", {})
    reg("into empty db", {"username": "first", "password": "p", "email": "e"}, EMPTY)

    for name, body in (("correct", {"username": "name1", "password": "pass1"}),
                       ("wrong password", {"username": "name1", "password": "nope"}),
                       ("unknown user", {"username": "ghost", "password": "p"}),
                       ("missing password", {"username": "name1"}), ("empty object", {})):
        add("auth_login", name, "POST", "/users/v1/login", body=body)

    for label, auth in AUTH_VARIANTS + [("valid", NAME1), ("admin", ADMIN), ("deleted user", GHOST),
                                        ("no sub", jwt_auth(None))]:
        add("user_me", label, "GET", "/me", auth=auth)

    for label, username in (("exists", "name1"), ("missing", "ghost"), ("sqli true", "x' OR '1'='1"),
                            ("sqli union", "x' UNION SELECT 1,'a','b','c',0 --"), ("syntax error", "a'b")):
        add("user_get_details", label, "GET", "/users/v1/{}", params=[username])

    def delete(name, target, auth):
        add("user_delete", name, "DELETE", "/users/v1/{}", params=[target], auth=auth)
    delete("admin deletes", "name1", ADMIN)
    delete("admin deletes self", "admin", ADMIN)
    delete("admin, missing target", "ghost", ADMIN)
    delete("member refused", "name2", NAME1)
    delete("actor no longer exists", "name1", GHOST)
    for label, auth in AUTH_VARIANTS:
        delete(label, "name1", auth)

    def email(name, body, auth=NAME1):
        add("user_update_email", name, "PUT", "/users/v1/{}/email", params=["name1"], auth=auth, body=body)
    email("valid", {"email": "new@mail.com"})
    email("valid, long tld", {"email": "a.b-c@x-y.museum"})
    email("no at", {"email": "newmail.com"})
    email("one-letter tld", {"email": "a@b.c"})
    email("other user in path", {"email": "n2@mail.com"}, jwt_auth("name2"))
    email("no header", {"email": "new@mail.com"}, None)
    email("expired", {"email": "new@mail.com"}, jwt_auth(exp=-3600))
    email("actor no longer exists", {"email": "new@mail.com"}, GHOST)
    email("missing field, no auth", {}, None)

    def password(name, target, body, auth=NAME1):
        add("user_update_password", name, "PUT", "/users/v1/{}/password", params=[target], auth=auth, body=body)
    password("own", "name1", {"password": "n3w"})
    password("someone else (BOLA)", "name2", {"password": "n3w"})
    password("missing target", "ghost", {"password": "n3w"})
    password("empty password", "name1", {"password": ""})
    password("no password field", "name1", {})
    password("no header", "name1", {"password": "n3w"}, None)
    password("expired", "name1", {"password": "n3w"}, jwt_auth(exp=-3600))

    def create(name, body, auth=NAME1):
        add("book_create", name, "POST", "/books/v1", auth=auth, body=body)
    create("new book", {"book_title": "mine", "secret": "s"})
    create("own duplicate title", {"book_title": "bookTitle77", "secret": "s"})
    create("title owned by another", {"book_title": "bookTitle85", "secret": "s"})
    create("missing secret", {"book_title": "x"})
    create("missing field, no auth", {}, None)
    create("no header", {"book_title": "x", "secret": "s"}, None)
    create("actor no longer exists", {"book_title": "x", "secret": "s"}, GHOST)
    create("actor gone, title taken", {"book_title": "bookTitle77", "secret": "s"}, GHOST)

    def get_book(name, title, auth=NAME1, fixture=STANDARD):
        add("book_get_details", name, "GET", "/books/v1/{}", fixture, params=[title], auth=auth)
    get_book("own", "bookTitle77")
    get_book("someone else's (BOLA)", "bookTitle85")
    get_book("missing", "nothing")
    get_book("orphan owner", "orphan", fixture=ORPHANS)
    get_book("no owner", "nobody", fixture=ORPHANS)
    for label, auth in AUTH_VARIANTS:
        get_book(label, "bookTitle77", auth)
    return cases


if __name__ == "__main__":
    out = DEV / "handwritten.jsonl"
    write(out, build())
    print(f"{out}: {len(build())} cases")
