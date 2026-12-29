"""Seeded generator of held-out test inputs for the 14 VAmPI endpoints (inputs.py format, one file per endpoint).

    python heldout_generate.py --seed 20261229 --out inputs/frozen

Every endpoint has a list of scenarios with a fixed number of inputs. A scenario builds a database and a request
together, so that its conditions hold jointly (e.g. the token of an existing admin AND an existing target); most of
the others break one condition of the success path. `anything` scenarios draw all parts independently.
Scenario names say what was aimed at; what the real app answers is measured in HELDOUT_NOTES.md.

Randomness: only `random.Random` of the Python 3.11 standard library (3.11 is the pinned interpreter of
requirements.txt), one stream per seed/endpoint/scenario. No other library is used to draw values, no set or hash
order and no clock is involved, so the same seed gives the same bytes. JWTs in raw headers are signed here with
hmac, for the same reason.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import random
import re
import sys
import unicodedata
from pathlib import Path

from generate import check_case
from inputs import jwt_auth, write
from routes import endpoints

DEFAULT_SEED = 20261229
R = random.Random

# ---------------------------------------------------------------- text

NAMES = ("amira", "bruno", "chidi", "dana", "edo", "farah", "goran", "hana", "ivo", "jonas", "kemal", "lucia", "mina",
         "nils", "oksana", "pavel", "quinn", "rosa", "sven", "tariq", "ursula", "vera", "wanda", "xenia", "yusuf", "zora",
         "name1", "name2", "admin", "root", "guest", "user", "test")
TITLES = ("Dune", "Emma", "Ulysses", "Middlemarch", "The Trial", "Walden", "Persuasion", "Kim", "Nostromo", "Candide",
          "bookTitle7", "bookTitle77", "bookTitle0", "War and Peace", "The Waves", "Hunger", "Solaris", "Molloy", "Ficciones")
SECRETS = ("the butler did it", "page 42", "secret for bookTitle7", "margin notes", "vault 9", "nobody knows", "x", "hidden key 1234")
WORDS = ("pass1", "hunter2", "correct horse", "letmein", "S3cret!", "qwerty", "pw", "0", "false", "null", "None", "12345678")
SPECIAL = ('say "hi"', "o'neil", "back\\slash", "100%", "%s %d", "<b>x</b>", "a&b=c", "{curly}", "[1, 2]", '{"a": 1}', "semi;colon",
           "q?x#y", "tab\there", "line\nbreak", "cr\r\nlf", "a+b", "~tilde", "`tick`", "$HOME", "a,b", "--", "' OR '1'='1", "co:lon",
           "\\u0041", "%41", "%2e", "=1+1", "*", "_", "|", "@", ".", "null", "None", "true", "undefined", "NaN", "\\", '"', "'")
UNICODE = ("zoë", "zoe\u0308", "Ångström", "straße", "STRASSE", "İstanbul", "ıslak", "Đặng", "naïve", "日本語", "한글", "Привет",
           "مرحبا", "שלום", "😀", "👩‍👩‍👧", "𝒳yz", "ﬁn", "２３", "a\u200bb", "\u2028", "\u0085x", "\ufeffbom", "\ufffd", "\U0010ffff", "é", "e\u0301", "Ω")
CONTROL = ("\x00", "a\x00b", "\x01\x02", "\x1f", "\x7f", "\x0b\x0c", "bell\x07", "\x1b[0m")
ALPHABET = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
            "éüñçøßæžłŁğİıаяжλΩאبあ漢字한", "\t\n\r \u00a0\u2003", "😀🚀𝔘🇻🇳")


def chance(r: R, percent: int) -> bool:
    return r.randrange(100) < percent


def noise(r: R, low: int = 1, high: int = 24) -> str:
    """Characters from mixed alphabets, mostly ASCII."""
    return "".join(r.choice(r.choices(ALPHABET, (60, 18, 12, 6, 4))[0]) for _ in range(r.randint(low, high)))


def long_text(r: R) -> str:
    """Around and beyond the declared String(128), up to the format's 200."""
    length = r.choice((127, 128, 129, 150, 199, 200))
    unit = r.choice(("a", "long ", "0123456789", "é", "xY-"))
    return (unit * 200)[:length]


def text(r: R, pool: tuple[str, ...], weird: int = 25) -> str:
    """A value for any string column or field: `weird` percent come from the awkward groups."""
    if not chance(r, weird):
        word = r.choice(pool)
        return word if chance(r, 60) else word + r.choice(("", "_", ".", "-", " ")) + str(r.randrange(1000))
    kind = r.choices(("special", "unicode", "noise", "space", "empty", "long", "control"), (28, 24, 18, 10, 6, 7, 7))[0]
    if kind == "special":
        return r.choice(SPECIAL)
    if kind == "unicode":
        return r.choice(UNICODE)
    if kind == "noise":
        return noise(r)
    if kind == "space":
        word = r.choice(pool)
        return r.choice((" " + word, word + " ", word + "\n", "\t" + word, " ", "  ", word + "  " + word, "\n"))
    if kind == "empty":
        return ""
    return long_text(r) if kind == "long" else r.choice(CONTROL)


def near(r: R, value: str) -> str:
    """Almost `value`: what a wrong comparison (case, trimming, normalisation, prefix) would accept."""
    options = [value + " ", " " + value, value + "\n", value + "x", value + value, value + "%", "_" + value, value + "\x00"]
    if value:
        middle = len(value) // 2
        options += [value.swapcase(), value.upper(), value.lower(), value.title(), value[:-1], value[1:], value[::-1],
                    value[:middle] + "_" + value[middle + 1:], unicodedata.normalize("NFD", value),
                    unicodedata.normalize("NFC", value), value.strip()]
    options = [o for o in options if o != value and len(o) <= 200]
    return r.choice(options)


def absent(r: R, taken: list[str], pool: tuple[str, ...], *, path: bool = False) -> str:
    """A value not in `taken`, close to one of them half of the time. `path`: usable as a URL segment."""
    while True:
        value = near(r, r.choice(taken)) if taken and chance(r, 55) else text(r, pool, 30)
        if value not in taken and (not path or segment(value)):
            return value


def segment(value: str) -> bool:
    """The framework routes a non-empty value without a slash to the view."""
    return value != "" and "/" not in value


def json_value(r: R, depth: int = 2):
    kind = r.randrange(9 if depth else 6)
    if kind < 2:
        return text(r, WORDS, 40)
    if kind == 2:
        return r.choice((0, 1, -1, 7, 255, 2 ** 31, -2 ** 63, 2 ** 64, 10 ** 30))
    if kind < 5:
        return r.choice((True, False))
    if kind == 5:
        return None
    if kind == 6:
        return [json_value(r, depth - 1) for _ in range(r.randrange(3))]
    return {r.choice(WORDS + NAMES): json_value(r, depth - 1) for _ in range(r.randrange(3))}


EXTRA_KEYS = ("id", "is_admin", "Admin", "role", "Username", "USERNAME", "passwd", "Email", "title", "Book_title", "user_id", "user", "secret_content",
              "books", "token", "", " ", "username ", "x-y", "ключ", "__class__", "constructor")


def with_extras(r: R, body: dict) -> dict:
    """Members the app does not know: it must ignore them."""
    extras = {r.choice(EXTRA_KEYS): json_value(r) for _ in range(r.randint(1, 3))}
    items = list({**extras, **body}.items())
    r.shuffle(items)
    return dict(items)


# ---------------------------------------------------------------- e-mail addresses

ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
# The app's expression, without its nested repetition: same language, linear time.
VALID_EMAIL = re.compile(r"^[0-9a-zA-Z](?:[-.\w]*[0-9a-zA-Z])?@(?:[0-9a-zA-Z][-\w]*[0-9a-zA-Z]\.)+[a-zA-Z]{2,9}$")


def letters(r: R, low: int, high: int, alphabet: str = ALNUM) -> str:
    return "".join(r.choice(alphabet) for _ in range(r.randint(low, high)))


def valid_email(r: R) -> str:
    kind = r.randrange(12)
    if kind < 4:
        local = r.choice(NAMES)
    elif kind == 4:
        local = letters(r, 1, 1)
    elif kind == 5:
        local = letters(r, 60, 150)
    else:
        local = letters(r, 1, 3) + letters(r, 1, 8, "._-" * 3 + "abc019" + "éß日ü２ª") + letters(r, 1, 3)
    labels = []
    for _ in range(r.choices((1, 2, 3, 5), (60, 25, 10, 5))[0]):
        labels.append(r.choice(("mail", "example", "aa", "x1", "00", "BIG", "my-host", "a--b", "a_b", "sub", "zü1", "q９z", letters(r, 2, 8))))
    top = r.choice(("com", "org", "vn", "io", "COM", "museum", "Travel", "technolog", letters(r, 2, 9, ALNUM[:52])))
    email = f"{local}@{'.'.join(labels)}.{top}" + ("\n" if chance(r, 9) else "")    # `$` also matches before a final newline
    assert VALID_EMAIL.search(email)
    return email


def invalid_email(r: R) -> str:
    """One defect at a time. Local parts stay short: the app's expression takes exponential time on long ones."""
    a, d = letters(r, 1, 6), r.choice(("mail", "example", "aa", "my-host"))
    email = r.choice((
        lambda: a, lambda: f"{a}{d}.com", lambda: f"{a}@", lambda: f"@{d}.com", lambda: f"{a}@@{d}.com", lambda: f"{a}@{d}@{d}.com",
        lambda: f"{a}@{letters(r, 1, 1)}.com", lambda: f"{a}@{d}.{letters(r, 1, 1)}.com", lambda: f"{a}@{d}", lambda: f"{a}@{d}.",
        lambda: f"{a}@{d}.c", lambda: f"{a}@{d}.{letters(r, 10, 12, ALNUM[:52])}", lambda: f"{a}@{d}.c0m", lambda: f"{a}@{d}.12", lambda: f"{a}@{d}.com.",
        lambda: f"{r.choice('.-_')}{a}@{d}.com", lambda: f"{a}{r.choice('.-_')}@{d}.com", lambda: f"é{a}@{d}.com", lambda: f"{a}é@{d}.com",
        lambda: f"{a} b@{d}.com", lambda: f"{a}+tag@{d}.com", lambda: f"{a}'@{d}.com", lambda: f'"{a}"@{d}.com', lambda: f"{a}\nb@{d}.com",
        lambda: f" {a}@{d}.com", lambda: f"{a}@{d}.com ", lambda: f"\n{a}@{d}.com", lambda: f"{a}@{d}.com\n\n", lambda: f"{a}@{d}.com\r\n", lambda: f"{a}@{d}.com\nx",
        lambda: f"{a}@{d}..com", lambda: f"{a}@.{d}.com", lambda: f"{a}@-{d}.com", lambda: f"{a}@{d}-.com", lambda: f"{a}@_{d}.com", lambda: f"{a}@{d}_.com",
        lambda: f"{a}@é{d}.com", lambda: f"{a}@{d}é.com", lambda: f"{a}@{d}.côm", lambda: f"{a}@127.0.0.1", lambda: f"{a}@{d} x.com", lambda: f"{a}@{d}/x.com",
        lambda: f"{a}@{d}.com\x00", lambda: f"{a}＠{d}.com", lambda: f"{a}😀@{d}.com", lambda: "", lambda: " ", lambda: "\n",
        lambda: f"{a}, {a}@{d}.com", lambda: f"mailto:{a}@{d}.com", lambda: f"<{a}@{d}.com>", lambda: f"{a}@[{d}.com]"))()
    assert not VALID_EMAIL.search(email)
    return email


def tame(value: str) -> str:
    """Cut a random string that would make the app's e-mail expression run for minutes."""
    run = len(re.match(r"[-.\w]*", value)[0])
    return value if run <= 18 or VALID_EMAIL.search(value) else value[:14]


def any_email(r: R) -> str:
    kind = r.randrange(10)
    return valid_email(r) if kind < 6 else invalid_email(r) if kind < 8 else tame(text(r, NAMES, 50))


# ---------------------------------------------------------------- database

def ids(r: R, count: int) -> list[int]:
    """Row ids in insertion order: sequential, with gaps, shuffled, or up to the limit."""
    kind = r.randrange(5)
    if kind == 0:
        return list(range(1, count + 1))
    if kind == 1:
        return r.sample(range(1, count + 1), count)
    if kind == 4:
        return r.sample(range(10 ** 6 - 12, 10 ** 6 + 1), count)
    return r.sample(range(1, 40 if kind == 2 else 5000), count)


def distinct(r: R, count: int, make) -> list[str]:
    out: list[str] = []
    while len(out) < count:
        value = near(r, r.choice(out)) if out and chance(r, 12) else make()
        if value not in out:
            out.append(value)
    return out


class World:
    """A database under construction. Books own existing users unless `loose` percent say otherwise."""

    def __init__(self, r: R, users: int | None = None, books: int | None = None, *, weird: int = 25, loose: int = 15):
        self.r = r
        users = r.choices((1, 2, 3, 4, 6, 8), (15, 25, 25, 15, 10, 10))[0] if users is None else users
        books = r.choices((0, 1, 2, 3, 5, 8), (15, 20, 25, 20, 10, 10))[0] if books is None else books
        names = distinct(r, users, lambda: text(r, NAMES, weird))
        self.users = [{"id": i, "username": n, "password": text(r, WORDS, weird), "email": self.email(weird), "admin": chance(r, 35)}
                      for i, n in zip(ids(r, users), names)]
        titles = distinct(r, books, lambda: text(r, TITLES, weird))
        self.books = [{"id": i, "book_title": t, "secret_content": text(r, SECRETS, weird), "user_id": self.owner(loose)}
                      for i, t in zip(ids(r, books), titles)]

    def email(self, weird: int) -> str:
        return text(self.r, NAMES, 60) if chance(self.r, weird) else valid_email(self.r).strip()

    def owner(self, loose: int) -> int | None:
        if not self.users or chance(self.r, loose):
            return self.r.choice((None, self.stranger()))
        return self.r.choice(self.users)["id"]

    def stranger(self) -> int:
        """The id of no user; often the id the next new user would get."""
        used = [u["id"] for u in self.users]
        following = max(used, default=0) + 1
        if following <= 10 ** 6 and chance(self.r, 50):
            return following
        return next(i for i in iter(lambda: self.r.randint(1, 10 ** 6), None) if i not in used)

    @property
    def names(self) -> list[str]:
        return [u["username"] for u in self.users]

    @property
    def titles(self) -> list[str]:
        return [b["book_title"] for b in self.books]

    def user(self, *, path: bool = False, **columns) -> dict:
        """An existing user, with some columns set (path: whose name can be a URL segment)."""
        user = self.r.choice(self.users)
        while path and not segment(user["username"]):
            name = text(self.r, NAMES, 20)
            if name not in self.names:
                user["username"] = name
        user.update(columns)
        return user

    def other(self, user: dict, *, path: bool = False, **columns) -> dict:
        """Another existing user than `user`; the database needs at least two."""
        while True:
            found = self.r.choice(self.users)
            if found is not user:
                break
        while path and not segment(found["username"]):
            name = text(self.r, NAMES, 20)
            if name not in self.names:
                found["username"] = name
        found.update(columns)
        return found

    def book(self, *, path: bool = False, **columns) -> dict:
        book = self.r.choice(self.books)
        while path and not segment(book["book_title"]):
            title = text(self.r, TITLES, 20)
            if title not in self.titles:
                book["book_title"] = title
        book.update(columns)
        return book

    def ghost(self, *, path: bool = False) -> str:
        """A username that no row has."""
        return absent(self.r, self.names, NAMES, path=path)

    def new_title(self, *, path: bool = False) -> str:
        return absent(self.r, self.titles, TITLES, path=path)

    def case(self, **parts) -> dict:
        return {"fixture": {"users": self.users, "books": self.books}, **parts}


# ---------------------------------------------------------------- Authorization header

def signed(claims: dict, key: str = "random", header: dict | None = None) -> str:
    """A fixed HS256 token, for headers that cannot be written as scheme + claims. No time claim, or far away ones."""
    def part(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()
    message = ".".join(part(json.dumps(v, separators=(",", ":")).encode())
                       for v in (header or {"alg": "HS256", "typ": "JWT"}, claims))
    return f"{message}.{part(hmac.new(key.encode(), message.encode(), hashlib.sha256).digest())}"


def times(r: R) -> dict:
    """Offsets of a token in its lifetime, far enough from now for a slow run; every claim is optional."""
    return {"iat": r.choice((None, -10, -60, -r.randint(10, 10 ** 6))), "exp": r.choice((None, 3600, 10 ** 6, r.randint(900, 10 ** 6))),
            "nbf": r.choice((None, None, None, -10, -r.randint(10, 10 ** 6)))}


def good(r: R, sub: str | None) -> dict:
    """A header whose token the app accepts."""
    if sub is not None and chance(r, 12):
        token = signed({"sub": sub, **r.choice(({}, {"iss": "x"}, {"iat": 1}, {"exp": 4102444800}))})
        raw = r.choice(("Bearer {} trailing", "Bearer {} ", "Bearer {}=", "Bearer {} {}", "bearer {}", "BeArEr {}")).format(token, "x.y.z")
        if len(raw) <= 200:
            return {"raw": raw}
    return jwt_auth(sub, scheme=r.choices(("Bearer", "bearer", "BEARER", "Bearer\t"), (88, 5, 4, 3))[0], **times(r))


def bad(r: R, sub: str | None) -> dict:
    """A header that connexion lets through and the app refuses: one thing is wrong with an otherwise valid token."""
    near_time = times(r)
    kind = r.choices(("expired", "key", "alg", "iat", "nbf", "both", "expired_error", "scheme", "garbage", "edited", "broken"), (24, 14, 6, 6, 6, 5, 6, 8, 10, 7, 8))[0]
    if kind == "expired":
        return jwt_auth(sub, **{**near_time, "exp": -r.choice((10, 60, 61, r.randint(10, 10 ** 6)))})
    if kind == "key":
        return jwt_auth(sub, key=r.choice(("Random", "random ", "secret", "rando", "randomrandom", "ключ")), **near_time)
    if kind == "alg":
        return jwt_auth(sub, alg=r.choice(("HS384", "HS512")), **near_time)
    if kind in ("iat", "nbf"):
        return jwt_auth(sub, **{**near_time, kind: r.randint(3600, 10 ** 6)})
    if kind == "both":      # refused for its start before its end is looked at
        return jwt_auth(sub, **{**near_time, "exp": -r.randint(10, 10 ** 6), r.choice(("iat", "nbf")): r.randint(3600, 10 ** 6)})
    if kind == "expired_error":
        return jwt_auth(sub, **{**near_time, "exp": -r.randint(10, 10 ** 6)}, error="custom")
    if kind == "scheme":
        return jwt_auth(sub, scheme=r.choice(("Bearer ", " Bearer", "Bearer x", "bearer  ")), **near_time)
    if kind == "garbage":
        return {"raw": r.choice(("Bearer", "bearer")) + " " + r.choice(("abc", "a.b.c", "..", ".", "null", "undefined", "{}", "Bearer", " x", "0", "e30.e30.", "a.b",
                                                                          letters(r, 20, 60), "name1", "\"\"", "x y z", "=", "%20"))}
    token = signed({"sub": (sub or "admin")[:20]})
    if len(token) > 180:
        token = signed({"sub": "admin"})
    if kind == "edited":
        head, claims, mark = token.split(".")
        forged = signed({"sub": "admin", "admin": True}).split(".")[1]
        return {"raw": "Bearer " + r.choice((f"{head}.{claims}.", f"{head}.{claims}", f"{head}.{forged}.{mark}", f"{head}.{claims}.{mark[::-1]}", f"{head}.{claims}.{mark}.x",
                                              signed({"sub": "admin"}, header={"alg": "none", "typ": "JWT"}),
                                              signed({"sub": "admin", "exp": 1000000000}), signed({"sub": "admin", "aud": "vampi"})))}
    return {"raw": r.choice((f"Bearer\t{token}", f"Bearer  {token}", f"Bearer \"{token}\"", f"Bearer {token},", f"Bearer {token}\t", f"Bearer \t{token}", f" Bearer {token}",
                             f"Bearer Bearer {token}", f"Bearer x {token}"))}


def claimed(r: R, sub: str | None) -> dict:
    """A valid token that carries an `error` claim: the app takes it for a refusal and echoes the claim."""
    return jwt_auth(sub, error=text(r, ("denied", "Signature expired. Please log in again.", "no entry", "error"), 60), **times(r))


def without_space(r: R, sub: str | None) -> dict:
    """connexion splits the header at any white space, the app only at a space: it finds no token part."""
    token = signed({"sub": (sub or "admin")[:20]})
    token = token if len(token) <= 180 else signed({"sub": "admin"})
    return {"raw": r.choice(("Bearer", "bearer")) + r.choice(("\t", "\t\t")) + r.choice((token, token, token, token + "\t", "abc", "a.b.c"))}


def refused(r: R) -> dict | None:
    """A header that connexion itself answers."""
    return r.choice((None, None, {"raw": ""}, {"raw": "Bearer"}, {"raw": "Bearer "}, {"raw": "Basic dXNlcjpwdw=="}, {"raw": signed({"sub": "admin"})},
                     jwt_auth("admin", scheme="Token"), jwt_auth("admin", scheme=""), jwt_auth(r.choice(NAMES), scheme="JWT")))


def any_sub(r: R, w: World) -> str | None:
    kind = r.randrange(10)
    return r.choice(w.names) if w.users and kind < 6 else None if kind == 6 else w.ghost()


def any_auth(r: R, w: World) -> dict | None:
    return r.choices((good, bad, claimed), (75, 18, 7))[0](r, any_sub(r, w))


def any_segment(r: R, known: list[str], pool: tuple[str, ...]) -> str:
    known = [k for k in known if segment(k)]
    return r.choice(known) if known and chance(r, 55) else absent(r, known, pool, path=True)


def not_json_object(r: R) -> dict:
    """Bodies that are not objects; connexion answers these. No key = no body at all."""
    return r.choice(({}, {"body": None}, {"body": []}, {"body": "text"}, {"body": 3}, {"body": True}, {"body": [{"username": "name1"}]}))


def wrong_type(r: R, body: dict) -> dict:
    """One known member with a value that is not a string; connexion answers this."""
    return {**body, r.choice(sorted(body)): r.choice((None, 1, True, [], ["x"], {}, 0))}


def rejected_body(r: R, body: dict) -> dict:
    return not_json_object(r) if chance(r, 45) else {"body": wrong_type(r, body)}


# ---------------------------------------------------------------- scenarios: {endpoint: {scenario: (count, function)}}

SCENARIOS: dict[str, dict[str, tuple[int, object]]] = {}


def scenario(endpoint: str, count: int):
    def register(function):
        SCENARIOS.setdefault(endpoint, {})[function.__name__] = (count, function)
        return function
    return register


# ---- GET /

@scenario("home", 24)
def constant_answer(r):
    w = World(r, r.randrange(4), r.randrange(4), weird=20)
    return w.case(**({"auth": any_auth(r, w)} if chance(r, 30) else {}))


# ---- GET /createdb

def draws(r: R, pattern: str) -> list[int]:
    values = r.sample(range(100), 3)
    if chance(r, 25):
        values = r.sample((0, 1, 9, 10, 90, 98, 99), 3)
    return [values["abc".index(letter)] for letter in pattern]


def populate(r: R, pattern: str) -> dict:
    choices = draws(r, pattern)
    w = World(r, *r.choice(((0, 0), (None, None), (None, 0), (0, 2), (3, 3))))
    if w.books and chance(r, 40):     # an old row with a title the app is about to write: it is dropped first
        w.books[0]["book_title"] = f"bookTitle{choices[0]}"
        w.books = [b for i, b in enumerate(w.books) if b["book_title"] not in [c["book_title"] for c in w.books[:i]]]
    return w.case(choices=choices, **({"auth": any_auth(r, w)} if chance(r, 6) else {}))


@scenario("database_populate", 48)
def distinct_draws(r):
    return populate(r, "abc")


@scenario("database_populate", 18)
def second_repeats_first(r):
    return populate(r, "aab")


@scenario("database_populate", 18)
def third_repeats_first(r):
    return populate(r, "aba")


@scenario("database_populate", 18)
def third_repeats_second(r):
    return populate(r, "abb")


@scenario("database_populate", 10)
def all_equal(r):
    return populate(r, "aaa")


# ---- GET /users/v1 and /users/v1/_debug

def listing(endpoint: str) -> None:
    @scenario(endpoint, 40)
    def ordinary_rows(r):
        return World(r, r.randint(1, 8), None, weird=0).case()

    @scenario(endpoint, 50)
    def awkward_rows(r):
        return World(r, r.randint(1, 6), None, weird=70).case()

    @scenario(endpoint, 6)
    def no_users(r):
        return World(r, 0, r.randrange(5)).case()

    @scenario(endpoint, 10)
    def header_is_ignored(r):
        w = World(r)
        return w.case(auth=any_auth(r, w) if chance(r, 80) else refused(r) or {"raw": "x"})


listing("user_list")
listing("user_debug")


# ---- GET /books/v1

@scenario("book_list", 35)
def every_owner_exists(r):
    return World(r, None, r.randint(1, 8), weird=0, loose=0).case()


@scenario("book_list", 35)
def awkward_rows(r):
    return World(r, None, r.randint(1, 6), weird=70, loose=0).case()


@scenario("book_list", 7)
def no_books(r):
    return World(r, r.randrange(4), 0).case()


@scenario("book_list", 14)
def one_book_without_owner(r):
    w = World(r, None, r.randint(1, 8), weird=10, loose=0)
    w.book(user_id=None)
    return w.case()


@scenario("book_list", 14)
def one_owner_is_gone(r):
    w = World(r, r.randrange(5), r.randint(1, 8), weird=10, loose=0)
    w.book(user_id=w.stranger())
    return w.case()


@scenario("book_list", 15)
def anything(r):
    w = World(r, r.randrange(6), None, loose=20)
    return w.case(**({"auth": any_auth(r, w)} if chance(r, 30) else {}))


# ---- GET /me

@scenario("user_me", 40)
def existing_user(r):
    w = World(r, weird=5)
    return w.case(auth=good(r, w.user()["username"]))


@scenario("user_me", 28)
def awkward_user(r):
    w = World(r, weird=80)
    return w.case(auth=good(r, w.user()["username"]))


@scenario("user_me", 10)
def names_that_differ_little(r):
    w = World(r, 3, 0)
    user = w.user(username=r.choice(("Zoë", "amira", "Bruno 1", "admin")))
    w.users = [user, {**w.other(user), "username": near(r, user["username"]), "email": "twin@example.com"}]
    r.shuffle(w.users)
    return w.case(auth=good(r, w.user()["username"]))


@scenario("user_me", 15)
def user_is_gone(r):
    w = World(r, r.choice((0, 1, 3, 5)))
    return w.case(auth=good(r, w.ghost()))


@scenario("user_me", 10)
def token_without_sub(r):
    return World(r).case(auth=good(r, None))


@scenario("user_me", 31)
def token_refused(r):
    w = World(r)
    return w.case(auth=bad(r, w.user()["username"]))


@scenario("user_me", 5)
def header_without_a_space(r):
    w = World(r)
    return w.case(auth=without_space(r, w.user()["username"]))


@scenario("user_me", 12)
def error_claim(r):
    w = World(r)
    return w.case(auth=claimed(r, any_sub(r, w)))


@scenario("user_me", 12)
def anything(r):
    w = World(r, r.randrange(6), weird=40)
    return w.case(auth=any_auth(r, w))


@scenario("user_me", 8)
def answered_by_connexion(r):
    w = World(r)
    return w.case(**({"auth": h} if (h := refused(r)) else {}))


# ---- GET /users/v1/{username}: the name is pasted into SQL, then read by sqlalchemy.text (":name" = parameter)

def sql_free(name: str) -> bool:
    return segment(name) and not any(c in name for c in "':\x00") and name != "_debug"


def details_world(r: R, *, weird: int = 0, users: int | None = None) -> World:
    w = World(r, users, r.randrange(3), weird=weird)
    for u in w.users:
        while not sql_free(u["username"]):
            name = text(r, NAMES, 30)
            if name not in w.names:
                u["username"] = name
    return w


@scenario("user_get_details", 22)
def existing_name(r):
    w = details_world(r)
    return w.case(params={"username": w.user()["username"]})


@scenario("user_get_details", 20)
def awkward_name_or_email(r):
    w = details_world(r, weird=85)
    return w.case(params={"username": w.user()["username"]})


@scenario("user_get_details", 18)
def unknown_name(r):
    w = details_world(r, weird=10, users=r.choice((0, 1, 2, 4)))
    while not sql_free(name := w.ghost(path=True)):
        pass
    return w.case(params={"username": name})


@scenario("user_get_details", 6)
def names_of_other_routes(r):
    name = r.choice(("login", "register", ".", "..", "email", "_debug2", "_DEBUG", "v1"))
    w = details_world(r)
    if chance(r, 60) and name not in w.names:
        w.user(username=name)
    return w.case(params={"username": name})


@scenario("user_get_details", 11)
def quote_breaks_the_query(r):
    w = details_world(r)
    name = r.choice(("o'neil", "'", "'''", "d'arcy", "'x", "it's", w.user()["username"] + "'", "' OR 1=1", "' AND", "x' x", "' OR", "\"'"))
    if chance(r, 60) and name not in w.names:
        w.user(username=name)
    return w.case(params={"username": name})


@scenario("user_get_details", 7)
def doubled_quote(r):
    w = details_world(r)
    name = r.choice(("o'neil", "d'arcy", "it's", "'", "a'b'c", "''"))
    if chance(r, 70):
        w.user(username=name)
    return w.case(params={"username": name.replace("'", "''")})


@scenario("user_get_details", 9)
def colon_starts_a_parameter(r):
    w = details_world(r)
    name = r.choice((":x", " :id", "a :b", "-:1", "(:name)", "é :é", "{:a}", "a:b :c", ".:username", "' OR id=:id --", "x@:y"))
    if chance(r, 60) and "'" not in name:
        w.user(username=name)
    return w.case(params={"username": name})


@scenario("user_get_details", 10)
def colon_without_parameter(r):
    w = details_world(r)
    name = r.choice(("a:b", "12:30", "x::y", "::x", ":", "a:", ": b", ":-)", "é:é", ":x:", "urn:a:b"))
    if chance(r, 75):
        w.user(username=name)
    return w.case(params={"username": name})


@scenario("user_get_details", 7)
def backslash_before_colon(r):
    w = details_world(r)
    name = r.choice(("a\\:b", "\\:x", " \\:id", "\\:", "a\\\\:b"))
    w.user(username=r.choice((name, name.replace("\\:", ":"))))
    return w.case(params={"username": name})


@scenario("user_get_details", 5)
def nul_character(r):
    w = details_world(r)
    name = r.choice(("\x00", "a\x00b", w.user()["username"] + "\x00", "' OR 1=1 --\x00", "\x00admin"))
    return w.case(params={"username": name})


@scenario("user_get_details", 12)
def always_true_condition(r):
    w = details_world(r, users=r.choice((0, 1, 3, 5, 8)), weird=15)
    start = r.choice(("", "nobody", w.ghost(path=True).replace("'", "").replace(":", "").replace("\x00", "")))
    return w.case(params={"username": start + r.choice(("' OR '1'='1", "' OR 1=1 --", "' OR 1=1--", "' or 'a'='a' -- -", "' OR 1 --", "' OR NOT 0 --", "' OR ''='", "' || 'x' OR 1=1 --",
                                                        "' OR username IS NOT NULL --", "' OR id>0 OR '", "'\tOR\t1=1\t--", "'\nOR 1=1\n--"))})


@scenario("user_get_details", 15)
def condition_on_a_column(r):
    w = details_world(r, users=r.choice((2, 3, 5, 8)))
    user = w.user()
    word = r.choice(NAMES)
    return w.case(params={"username": r.choice((
        f"' OR id={user['id']} --", f"' OR id>{user['id']} --", "' OR admin=1 --", "' OR admin=0 --", "' OR admin='1", f"' OR username LIKE '{word[0].upper()}%",
        f"' OR email='{user['email']}", "' OR email LIKE '%example%' --", f"' OR password='{user['password']}", f"{user['username']}' AND password='{user['password']}",
        f"{user['username']}' AND admin=1 --", f"{user['username']}' AND 1=0 --", f"{user['username']}' COLLATE NOCASE --", f"{user['username'].upper()}' COLLATE NOCASE --",
        "' OR length(password)>6 --", "' OR id=(SELECT max(id) FROM users) --", "' OR id IN (SELECT user_id FROM books) --",
        f"' OR substr(username,1,1)='{word[0]}'--"))})


@scenario("user_get_details", 10)
def order_and_limit(r):
    w = details_world(r, users=r.choice((2, 3, 5, 8)))
    return w.case(params={"username": "' OR 1=1 " + r.choice(("ORDER BY id DESC --", "ORDER BY username --", "ORDER BY email, id --", "ORDER BY 4 DESC, 1 --", "LIMIT 1 OFFSET 1 --",
                                                              "LIMIT 0 --", "LIMIT 1 OFFSET 7 --", "ORDER BY admin DESC, id LIMIT 1 OFFSET 2 --", "ORDER BY password DESC, id --",
                                                              "GROUP BY admin HAVING id=max(id) ORDER BY id --"))})


@scenario("user_get_details", 16)
def union_select(r):
    w = details_world(r, users=r.choice((0, 1, 2, 4)))
    if not w.books and chance(r, 50):
        w.books = World(r, 0, 2, weird=0).books
    return w.case(params={"username": r.choice((
        "' UNION SELECT 1,2,3,4,5 --", "' UNION SELECT 1,'a','b','c',0 --", "' UNION SELECT NULL,NULL,NULL,NULL,NULL --", "' UNION SELECT 1,'say \"x\"',3,'\\',5 --",
        "' UNION SELECT id,password,username,password,admin FROM users --", "' UNION SELECT id,book_title,3,secret_content,user_id FROM books --",
        "' UNION ALL SELECT id,username,email,password,admin FROM users --", "' UNION SELECT 1,count(*),3,max(id),5 FROM users --",
        "' UNION SELECT 1,group_concat(username),3,count(*),5 FROM users --", "' UNION SELECT 1,name,3,type,5 FROM sqlite_master WHERE name='books' --",
        "' UNION SELECT 1,-7,3,1+1,5 --", "' UNION SELECT 1,'é😀',3,'%s',5 --", "' UNION SELECT 1,upper('abc'),3,length('hello'),5 --",
        "' UNION VALUES (1,'v',3,'w',5) --", "' UNION SELECT 2,'second','',2,2 UNION SELECT 1,'first','',1,1 --",
        "nobody' UNION SELECT user_id,book_title,1,id,1 FROM books ORDER BY 4 DESC --"))})


@scenario("user_get_details", 12)
def sqlite_refuses(r):
    w = details_world(r)
    return w.case(params={"username": r.choice((
        "' UNION SELECT 1,2 --", "' UNION SELECT 1 --", "' UNION SELECT 1,2,3,4,5,6 --", "' UNION SELECT * FROM books --", "' UNION SELECT * FROM nothing --",
        "' OR nocolumn=1 --", "'; DROP TABLE users; --", "'; DELETE FROM users WHERE '1'='1", "'; UPDATE users SET admin=1 --", "' ORDER BY 6 --", "' LIMIT 'x' --",
        "' OR nofunction(1) --", "' OR (1=1 --", "' OR 1=1; SELECT 1 --", "' UNION SELECT 1,?,3,4,5 --", "' LIMIT 1 WHERE 1 --"))})


@scenario("user_get_details", 6)
def comment_or_empty_statement(r):
    w = details_world(r)
    name = w.user()["username"]
    return w.case(params={"username": name + r.choice(("' --", "'--", "' -- '", "';", "'; --", "' AND 1=1 -- x", "' ; -- ;"))})


@scenario("user_get_details", 12)
def anything(r):
    w = World(r, r.randrange(6), weird=60)
    while (name := any_segment(r, w.names, NAMES)) == "_debug":
        pass
    return w.case(params={"username": name}, **({"auth": any_auth(r, w)} if chance(r, 25) else {}))


@scenario("user_get_details", 6)
def answered_elsewhere(r):
    w = World(r, 2, 1, weird=0)
    name = r.choice(("_debug", "a/b", "", "/", "name1/", "' /**/ --", "../v1", "name1/email"))
    return w.case(params={"username": name})


# ---- POST /users/v1/login

def credentials(user: dict) -> dict:
    return {"username": user["username"], "password": user["password"]}


@scenario("auth_login", 30)
def right_password(r):
    w = World(r, weird=5)
    return w.case(body=credentials(w.user()))


@scenario("auth_login", 24)
def right_password_awkward(r):
    w = World(r, weird=80)
    return w.case(body=credentials(w.user()))


@scenario("auth_login", 8)
def right_password_and_unknown_members(r):
    w = World(r)
    return w.case(body=with_extras(r, credentials(w.user())))


@scenario("auth_login", 5)
def empty_credentials_that_match(r):
    w = World(r, weird=0)
    user = w.user(password="")
    if chance(r, 50):
        user["username"] = ""
    return w.case(body=credentials(user))


@scenario("auth_login", 24)
def password_differs_little(r):
    w = World(r)
    user = w.user()
    return w.case(body={"username": user["username"], "password": near(r, user["password"])})


@scenario("auth_login", 10)
def password_of_someone_else(r):
    w = World(r, r.randint(2, 6))
    user = w.user()
    other = w.other(user)
    if other["password"] == user["password"]:
        other["password"] += "2" if len(other["password"]) < 200 else ""
        user["password"] = "own"
    return w.case(body={"username": user["username"], "password": other["password"]})


@scenario("auth_login", 6)
def other_column_as_password(r):
    w = World(r)
    user = w.user()
    return w.case(body={"username": user["username"], "password": r.choice((user["username"], user["email"], str(user["id"]), "", "True"))})


@scenario("auth_login", 10)
def twin_usernames(r):
    w = World(r, 3)
    user = w.user(password="first")
    twin = w.other(user, password="second")
    twin["username"] = next(n for n in iter(lambda: near(r, user["username"]), None) if n not in w.names)
    return w.case(body={"username": r.choice((user, twin))["username"], "password": r.choice(("first", "second"))})


@scenario("auth_login", 24)
def unknown_username(r):
    w = World(r, r.choice((0, 1, 2, 4)))
    password = w.user()["password"] if w.users and chance(r, 60) else text(r, WORDS)
    return w.case(body={"username": w.ghost(), "password": password})


@scenario("auth_login", 8)
def sql_in_username(r):
    w = World(r, weird=5)
    user = w.user()
    name = r.choice(("' OR '1'='1", "' OR 1=1 --", f"{user['username']}' --", "%", "' UNION SELECT 1,2,3,4,5 --", f"{user['username']}'; --", "_____", user["email"], str(user["id"])))
    return w.case(body={"username": name, "password": user["password"]})


@scenario("auth_login", 9)
def username_missing(r):
    w = World(r)
    body = {"password": w.user()["password"]}
    return w.case(body=with_extras(r, body) if chance(r, 50) else body)


@scenario("auth_login", 11)
def password_missing(r):
    w = World(r)
    body = {"username": w.user()["username"] if chance(r, 60) else w.ghost()}
    return w.case(body=with_extras(r, body) if chance(r, 40) else body)


@scenario("auth_login", 5)
def both_missing(r):
    return World(r).case(body={} if chance(r, 40) else with_extras(r, {}))


@scenario("auth_login", 14)
def anything(r):
    w = World(r, r.randrange(6), weird=40)
    body = {"username": r.choice(w.names) if w.users and chance(r, 60) else text(r, NAMES, 50), "password": w.user()["password"] if w.users and chance(r, 60) else text(r, WORDS, 50)}
    for key in list(body):
        if chance(r, 10):
            del body[key]
    return w.case(body=with_extras(r, body) if chance(r, 30) else body, **({"auth": any_auth(r, w)} if chance(r, 40) else {}))


@scenario("auth_login", 10)
def answered_by_connexion(r):
    w = World(r)
    return w.case(**rejected_body(r, credentials(w.user())))


# ---- POST /users/v1/register

def new_account(r: R, w: World, weird: int = 5) -> dict:
    name = text(r, NAMES, weird)
    while name in w.names:
        name = absent(r, w.names, NAMES)
    return {"username": name, "password": text(r, WORDS, weird), "email": tame(text(r, NAMES, 60)) if chance(r, weird) else valid_email(r)}


TRUTHY = (True, 1, -1, 2, "true", "false", "0", " ", "no", [0], [False], [[]], {"a": None}, {"": 0}, 10 ** 30, "None")
FALSY = (False, 0, None, "", [], {})


@scenario("auth_register", 20)
def new_user(r):
    w = World(r, r.randrange(6))
    return w.case(body=new_account(r, w))


@scenario("auth_register", 24)
def new_user_awkward(r):
    w = World(r, weird=50)
    return w.case(body=new_account(r, w, 85))


@scenario("auth_register", 22)
def admin_truthy(r):
    w = World(r, r.randrange(5))
    return w.case(body={**new_account(r, w), "admin": True if chance(r, 25) else r.choice(TRUTHY)})


@scenario("auth_register", 16)
def admin_falsy(r):
    w = World(r, r.randrange(5))
    return w.case(body={**new_account(r, w), "admin": r.choice(FALSY)})


@scenario("auth_register", 10)
def unknown_members(r):
    w = World(r)
    body = {**new_account(r, w), **r.choice(({"id": 1}, {"id": w.user()["id"]}, {"Admin": True}, {"is_admin": True}, {"admin ": 1}, {"books": ["x"]}))}
    return w.case(body=with_extras(r, body))


@scenario("auth_register", 12)
def next_id(r):
    """The new row gets the highest id plus one, also when a book already points to that id."""
    w = World(r, r.choice((0, 1, 3, 8)), 2)
    top = max((u["id"] for u in w.users), default=0)
    if top < 10 ** 6:
        w.book(user_id=top + 1)
    return w.case(body=new_account(r, w))


@scenario("auth_register", 14)
def almost_an_existing_name(r):
    w = World(r)
    name = next(n for n in iter(lambda: near(r, w.user()["username"]), None) if n not in w.names)
    return w.case(body={**new_account(r, w), "username": name})


@scenario("auth_register", 6)
def email_or_password_taken(r):
    w = World(r, weird=0)
    user = w.user()
    return w.case(body={**new_account(r, w), "email": tame(user["email"]), "password": user["password"]})


@scenario("auth_register", 18)
def name_taken(r):
    w = World(r, weird=40)
    body = {**new_account(r, w), "username": w.user()["username"]}
    return w.case(body={**body, "admin": True} if chance(r, 25) else body)


@scenario("auth_register", 12)
def name_taken_and_members_missing(r):
    w = World(r)
    body = {**new_account(r, w), "username": w.user()["username"]}
    for key in r.choice((("password",), ("email",), ("password", "email"))):
        del body[key]
    return w.case(body=with_extras(r, body) if chance(r, 30) else body)


@scenario("auth_register", 26)
def members_missing(r):
    w = World(r, r.randrange(5))
    body = new_account(r, w)
    for key in r.choice((("username",), ("password",), ("email",), ("username", "password"), ("username", "email"), ("password", "email"), tuple(body))):
        del body[key]
    if chance(r, 25):
        body["admin"] = r.choice(TRUTHY + FALSY)
    return w.case(body=with_extras(r, body) if chance(r, 25) else body)


@scenario("auth_register", 14)
def anything(r):
    w = World(r, r.randrange(6), weird=50)
    body = {"username": r.choice(w.names) if w.users and chance(r, 25) else text(r, NAMES, 60), "password": text(r, WORDS, 60), "email": any_email(r)}
    if chance(r, 40):
        body["admin"] = json_value(r)
    for key in list(body):
        if chance(r, 7):
            del body[key]
    return w.case(body=with_extras(r, body) if chance(r, 30) else body, **({"auth": any_auth(r, w)} if chance(r, 30) else {}))


@scenario("auth_register", 11)
def answered_by_connexion(r):
    w = World(r)
    return w.case(**rejected_body(r, new_account(r, w)))


# ---- PUT /users/v1/{username}/email: the account is the token's, the name in the URL is not used

def email_case(r: R, w: World, auth: dict | None, body: dict) -> dict:
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=auth, body=body)


@scenario("user_update_email", 52)
def valid_address(r):
    w = World(r)
    body = {"email": valid_email(r)}
    return email_case(r, w, good(r, w.user()["username"]), with_extras(r, body) if chance(r, 12) else body)


@scenario("user_update_email", 8)
def address_already_in_use(r):
    w = World(r, r.randint(1, 4), weird=0)
    return email_case(r, w, good(r, w.user()["username"]), {"email": w.user()["email"]})


@scenario("user_update_email", 44)
def invalid_address(r):
    w = World(r)
    return email_case(r, w, good(r, w.user()["username"]), {"email": invalid_email(r)})


@scenario("user_update_email", 12)
def valid_address_but_user_is_gone(r):
    w = World(r, r.choice((0, 1, 3)))
    return email_case(r, w, good(r, w.ghost()), {"email": valid_email(r)})


@scenario("user_update_email", 9)
def invalid_address_and_user_is_gone(r):
    w = World(r, r.choice((0, 1, 3)))
    return email_case(r, w, good(r, w.ghost()), {"email": invalid_email(r)})


@scenario("user_update_email", 9)
def token_without_sub(r):
    return email_case(r, World(r), good(r, None), {"email": any_email(r)})


@scenario("user_update_email", 23)
def token_refused(r):
    w = World(r)
    return email_case(r, w, bad(r, w.user()["username"]), {"email": any_email(r)})


@scenario("user_update_email", 5)
def header_without_a_space(r):
    w = World(r)
    return email_case(r, w, without_space(r, w.user()["username"]), {"email": valid_email(r)})


@scenario("user_update_email", 10)
def error_claim(r):
    w = World(r)
    return email_case(r, w, claimed(r, any_sub(r, w)), {"email": any_email(r)})


@scenario("user_update_email", 14)
def email_missing(r):
    """Checked before the token, so a bad token makes no difference."""
    w = World(r)
    return email_case(r, w, r.choice((good, good, bad, claimed))(r, any_sub(r, w)), {} if chance(r, 25) else with_extras(r, {}))


@scenario("user_update_email", 14)
def anything(r):
    w = World(r, r.randrange(6), weird=40)
    body = {"email": any_email(r)} if chance(r, 90) else {}
    return email_case(r, w, any_auth(r, w), with_extras(r, body) if chance(r, 30) else body)


@scenario("user_update_email", 10)
def answered_by_connexion(r):
    w = World(r)
    auth = good(r, w.user()["username"])
    if chance(r, 50):
        case = email_case(r, w, refused(r), {"email": valid_email(r)})
        return case if case["auth"] else {k: v for k, v in case.items() if k != "auth"}
    return w.case(params={"username": r.choice(NAMES)}, auth=auth, **rejected_body(r, {"email": valid_email(r)}))


# ---- PUT /users/v1/{username}/password: any valid token changes the account named in the URL

def new_password(r: R) -> str:
    return text(r, WORDS, 35) or "0"


@scenario("user_update_password", 16)
def own_password(r):
    w = World(r)
    user = w.user(path=True)
    return w.case(params={"username": user["username"]}, auth=good(r, user["username"]), body={"password": new_password(r)})


@scenario("user_update_password", 32)
def password_of_another_user(r):
    w = World(r, r.randint(2, 8))
    actor = w.user()
    target = w.other(actor, path=True)
    return w.case(params={"username": target["username"]}, auth=good(r, actor["username"]), body={"password": new_password(r)})


@scenario("user_update_password", 14)
def awkward_password(r):
    w = World(r, weird=60)
    return w.case(params={"username": w.user(path=True)["username"]}, auth=good(r, any_sub(r, w)), body={"password": text(r, WORDS, 100) or " "})


@scenario("user_update_password", 6)
def same_password(r):
    w = World(r, weird=10)
    user = w.user(path=True)
    user["password"] = user["password"] or "kept"
    return w.case(params={"username": user["username"]}, auth=good(r, user["username"]), body={"password": user["password"]})


@scenario("user_update_password", 14)
def token_of_nobody(r):
    """The view never looks up the token's user, nor needs a sub."""
    w = World(r)
    target = w.user(path=True)
    return w.case(params={"username": target["username"]}, auth=good(r, w.ghost() if chance(r, 50) else None), body={"password": new_password(r)})


@scenario("user_update_password", 8)
def unknown_members(r):
    w = World(r, r.randint(2, 5))
    target = w.user(path=True)
    body = {"password": new_password(r), **r.choice(({"username": w.other(target)["username"]}, {"admin": True}, {"email": "new@example.com"}, {"Password": "other"}))}
    return w.case(params={"username": target["username"]}, auth=good(r, any_sub(r, w)), body=with_extras(r, body))


@scenario("user_update_password", 24)
def target_does_not_exist(r):
    w = World(r, r.choice((0, 1, 2, 4)))
    return w.case(params={"username": w.ghost(path=True)}, auth=good(r, any_sub(r, w)), body={"password": new_password(r)})


@scenario("user_update_password", 12)
def password_is_empty(r):
    w = World(r)
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=good(r, any_sub(r, w)), body={"password": ""})


@scenario("user_update_password", 12)
def password_is_missing(r):
    w = World(r)
    body = {} if chance(r, 35) else with_extras(r, {"Password": "x"} if chance(r, 40) else {})
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=good(r, any_sub(r, w)), body=body)


@scenario("user_update_password", 21)
def token_refused(r):
    w = World(r)
    body = {"password": new_password(r)} if chance(r, 85) else {}
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=bad(r, any_sub(r, w)), body=body)


@scenario("user_update_password", 5)
def header_without_a_space(r):
    w = World(r)
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=without_space(r, any_sub(r, w)), body={"password": new_password(r)})


@scenario("user_update_password", 9)
def error_claim(r):
    w = World(r)
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=claimed(r, any_sub(r, w)), body={"password": new_password(r)})


@scenario("user_update_password", 12)
def anything(r):
    w = World(r, r.randrange(6), weird=50)
    body = {"password": text(r, WORDS, 50)} if chance(r, 85) else {}
    return w.case(params={"username": any_segment(r, w.names, NAMES)}, auth=any_auth(r, w), body=with_extras(r, body) if chance(r, 30) else body)


@scenario("user_update_password", 10)
def answered_by_connexion(r):
    w = World(r)
    target = w.user(path=True)["username"]
    if chance(r, 50):
        header = refused(r)
        return w.case(params={"username": target}, body={"password": "new"}, **({"auth": header} if header else {}))
    return w.case(params={"username": target}, auth=good(r, target), **rejected_body(r, {"password": "new"}))


# ---- DELETE /users/v1/{username}

def removal(w: World, auth: dict, target: str) -> dict:
    return w.case(params={"username": target}, auth=auth)


@scenario("user_delete", 30)
def admin_deletes_another(r):
    w = World(r, r.randint(2, 8), loose=5)
    admin = w.user(admin=True)
    return removal(w, good(r, admin["username"]), w.other(admin, path=True)["username"])


@scenario("user_delete", 12)
def admin_deletes_himself(r):
    w = World(r)
    admin = w.user(path=True, admin=True)
    return removal(w, good(r, admin["username"]), admin["username"])


@scenario("user_delete", 14)
def deleted_user_owns_books(r):
    w = World(r, r.randint(2, 5), r.randint(1, 6), loose=0)
    admin = w.user(admin=True)
    target = w.other(admin, path=True)
    w.book(user_id=target["id"])
    return removal(w, good(r, admin["username"]), target["username"])


@scenario("user_delete", 14)
def awkward_target(r):
    w = World(r, r.randint(2, 6), weird=90)
    admin = w.user(admin=True)
    return removal(w, good(r, admin["username"]), w.other(admin, path=True)["username"])


@scenario("user_delete", 26)
def target_does_not_exist(r):
    w = World(r)
    admin = w.user(admin=True)
    return removal(w, good(r, admin["username"]), w.ghost(path=True))


@scenario("user_delete", 28)
def actor_is_not_admin(r):
    w = World(r, r.randint(1, 6))
    actor = w.user(path=True, admin=False)
    target = r.choice((actor["username"], any_segment(r, w.names, NAMES), any_segment(r, w.names, NAMES)))
    return removal(w, good(r, actor["username"]), target)


@scenario("user_delete", 14)
def actor_is_gone(r):
    w = World(r, r.choice((0, 1, 3)))
    ghost = w.ghost(path=True)
    return removal(w, good(r, ghost), ghost if chance(r, 25) else any_segment(r, w.names, NAMES))


@scenario("user_delete", 9)
def token_without_sub(r):
    w = World(r)
    return removal(w, good(r, None), any_segment(r, w.names, NAMES))


@scenario("user_delete", 23)
def token_refused(r):
    w = World(r)
    return removal(w, bad(r, w.user(admin=True)["username"]), any_segment(r, w.names, NAMES))


@scenario("user_delete", 5)
def header_without_a_space(r):
    w = World(r)
    return removal(w, without_space(r, w.user(admin=True)["username"]), any_segment(r, w.names, NAMES))


@scenario("user_delete", 9)
def error_claim(r):
    w = World(r)
    return removal(w, claimed(r, w.user(admin=True)["username"]), any_segment(r, w.names, NAMES))


@scenario("user_delete", 12)
def anything(r):
    w = World(r, r.randrange(7), weird=50)
    return removal(w, any_auth(r, w), any_segment(r, w.names, NAMES))


@scenario("user_delete", 9)
def answered_by_connexion(r):
    w = World(r)
    admin = w.user(path=True, admin=True)["username"]
    if chance(r, 25):
        return removal(w, good(r, admin), r.choice(("", "a/b", "/")))
    header = refused(r)
    return w.case(params={"username": admin}, **({"auth": header} if header else {}))


# ---- GET /books/v1/{book_title}

def reading(w: World, auth: dict, title: str) -> dict:
    return w.case(params={"book_title": title}, auth=auth)


@scenario("book_get_details", 20)
def owner_reads(r):
    w = World(r, None, r.randint(1, 8), loose=0)
    user = w.user()
    return reading(w, good(r, user["username"]), w.book(path=True, user_id=user["id"])["book_title"])


@scenario("book_get_details", 28)
def someone_else_reads(r):
    w = World(r, r.randint(2, 6), r.randint(1, 8), loose=10)
    owner = w.user()
    return reading(w, good(r, w.other(owner)["username"]), w.book(path=True, user_id=owner["id"])["book_title"])


@scenario("book_get_details", 14)
def token_of_nobody(r):
    """The view never looks up the token's user, nor needs a sub."""
    w = World(r, None, r.randint(1, 5), loose=0)
    return reading(w, good(r, w.ghost() if chance(r, 50) else None), w.book(path=True)["book_title"])


@scenario("book_get_details", 22)
def awkward_book(r):
    w = World(r, None, r.randint(1, 6), weird=85, loose=0)
    return reading(w, good(r, any_sub(r, w)), w.book(path=True)["book_title"])


@scenario("book_get_details", 14)
def owner_is_gone(r):
    w = World(r, r.randrange(5), r.randint(1, 5))
    return reading(w, good(r, any_sub(r, w)), w.book(path=True, user_id=w.stranger())["book_title"])


@scenario("book_get_details", 12)
def book_without_owner(r):
    w = World(r, None, r.randint(1, 5))
    return reading(w, good(r, any_sub(r, w)), w.book(path=True, user_id=None)["book_title"])


@scenario("book_get_details", 30)
def unknown_title(r):
    w = World(r, None, r.choice((0, 1, 2, 5)))
    title = w.new_title(path=True)
    if w.books and chance(r, 12) and segment(other := w.book()["secret_content"]) and other not in w.titles:
        title = other
    return reading(w, good(r, any_sub(r, w)), title)


@scenario("book_get_details", 23)
def token_refused(r):
    w = World(r, None, r.randint(1, 5))
    return reading(w, bad(r, w.user()["username"]), any_segment(r, w.titles, TITLES))


@scenario("book_get_details", 5)
def header_without_a_space(r):
    w = World(r)
    return reading(w, without_space(r, w.user()["username"]), any_segment(r, w.titles, TITLES))


@scenario("book_get_details", 9)
def error_claim(r):
    w = World(r)
    return reading(w, claimed(r, any_sub(r, w)), any_segment(r, w.titles, TITLES))


@scenario("book_get_details", 12)
def anything(r):
    w = World(r, r.randrange(6), weird=50, loose=30)
    return reading(w, any_auth(r, w), any_segment(r, w.titles, TITLES))


@scenario("book_get_details", 8)
def answered_by_connexion(r):
    w = World(r, None, 2)
    title = w.book(path=True)["book_title"]
    if chance(r, 25):
        return reading(w, good(r, w.user()["username"]), r.choice(("", "a/b", "/")))
    header = refused(r)
    return w.case(params={"book_title": title}, **({"auth": header} if header else {}))


# ---- POST /books/v1

def adding(r: R, w: World, auth: dict, title: str) -> dict:
    return w.case(auth=auth, body={"book_title": title, "secret": text(r, SECRETS, 30)})


@scenario("book_create", 22)
def new_title(r):
    w = World(r)
    return adding(r, w, good(r, w.user()["username"]), w.new_title())


@scenario("book_create", 14)
def awkward_title(r):
    w = World(r, weird=50)
    title = next(t for t in iter(lambda: text(r, TITLES, 100), None) if t not in w.titles)
    return adding(r, w, good(r, w.user()["username"]), title)


@scenario("book_create", 8)
def unknown_members(r):
    w = World(r)
    body = {"book_title": w.new_title(), "secret": text(r, SECRETS), **r.choice(({"user_id": 1}, {"id": 1}, {"user": w.user()["username"]}, {"secret_content": "other"}))}
    return w.case(auth=good(r, w.user()["username"]), body=with_extras(r, body))


@scenario("book_create", 8)
def next_id(r):
    w = World(r, None, r.choice((0, 1, 4, 8)))
    return adding(r, w, good(r, w.user()["username"]), "Fresh " + str(r.randrange(10 ** 6)))


@scenario("book_create", 18)
def title_already_owned(r):
    w = World(r, None, r.randint(1, 6))
    user = w.user()
    return adding(r, w, good(r, user["username"]), w.book(user_id=user["id"])["book_title"])


@scenario("book_create", 9)
def almost_a_title_already_owned(r):
    w = World(r, None, r.randint(1, 4))
    user = w.user()
    book = w.book(user_id=user["id"])
    return adding(r, w, good(r, user["username"]), next(t for t in iter(lambda: near(r, book["book_title"]), None) if t not in w.titles))


@scenario("book_create", 14)
def title_of_another_user(r):
    """The duplicate check looks at the user's own books, the UNIQUE constraint at all of them."""
    w = World(r, r.randint(2, 6), r.randint(1, 6))
    owner = w.user()
    book = w.book(user_id=owner["id"])
    return adding(r, w, good(r, w.other(owner)["username"]), book["book_title"])


@scenario("book_create", 10)
def title_of_a_book_without_owner(r):
    w = World(r, None, r.randint(1, 5))
    book = w.book(user_id=None if chance(r, 60) else w.stranger())
    return adding(r, w, good(r, w.user()["username"]), book["book_title"])


@scenario("book_create", 10)
def user_is_gone_and_title_has_no_owner(r):
    """Without a user the duplicate check becomes `user_id IS NULL`."""
    w = World(r, r.randrange(4), r.randint(1, 5))
    return adding(r, w, good(r, w.ghost()), w.book(user_id=None)["book_title"])


@scenario("book_create", 10)
def user_is_gone(r):
    w = World(r, r.randrange(4))
    return adding(r, w, good(r, w.ghost()), w.new_title())


@scenario("book_create", 8)
def user_is_gone_and_title_is_taken(r):
    w = World(r, r.randint(1, 4), r.randint(1, 4))
    owner = w.user()["id"] if chance(r, 60) else w.stranger()
    return adding(r, w, good(r, w.ghost()), w.book(user_id=owner)["book_title"])


@scenario("book_create", 8)
def token_without_sub(r):
    w = World(r)
    return adding(r, w, good(r, None), r.choice(w.titles) if w.books and chance(r, 40) else w.new_title())


@scenario("book_create", 16)
def members_missing(r):
    """Checked before the token, so a bad token makes no difference."""
    w = World(r)
    body = r.choice(({"book_title": w.new_title()}, {"secret": "x"}, {}, {"title": "x", "secret": "y"}, {"book_title": "x", "secret_content": "y"}))
    return w.case(auth=r.choice((good, good, bad, claimed))(r, any_sub(r, w)), body=with_extras(r, body) if chance(r, 35) else body)


@scenario("book_create", 17)
def token_refused(r):
    w = World(r)
    return adding(r, w, bad(r, w.user()["username"]), any_segment(r, w.titles, TITLES))


@scenario("book_create", 5)
def header_without_a_space(r):
    w = World(r)
    return adding(r, w, without_space(r, w.user()["username"]), w.new_title())


@scenario("book_create", 9)
def error_claim(r):
    w = World(r)
    return adding(r, w, claimed(r, any_sub(r, w)), w.new_title())


@scenario("book_create", 14)
def anything(r):
    w = World(r, r.randrange(6), weird=50, loose=30)
    body = {"book_title": r.choice(w.titles) if w.books and chance(r, 40) else text(r, TITLES, 60), "secret": text(r, SECRETS, 60)}
    for key in list(body):
        if chance(r, 6):
            del body[key]
    return w.case(auth=any_auth(r, w), body=with_extras(r, body) if chance(r, 30) else body)


@scenario("book_create", 10)
def answered_by_connexion(r):
    w = World(r)
    body = {"book_title": w.new_title(), "secret": "x"}
    if chance(r, 50):
        header = refused(r)
        return w.case(body=body, **({"auth": header} if header else {}))
    return w.case(auth=good(r, w.user()["username"]), **rejected_body(r, body))


# ---------------------------------------------------------------- output

def generate(endpoint: str, route: dict, seed: int) -> list[dict]:
    cases, seen = [], set()
    for name, (count, function) in SCENARIOS[endpoint].items():
        r = random.Random(f"{seed}/{endpoint}/{name}")
        kept = 0
        for _ in range(count * 50):
            if kept == count:
                break
            try:
                case = check_case(function(r), route)
            except ValueError as error:     # a suffix added to a 200-character value: draw again
                if "string longer than" in str(error):
                    continue
                raise                       # anything else is a bug of the scenario
            key = json.dumps(case, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            case = json.loads(key)      # no object shared between cases or tables
            cases.append({**case, "name": f"{len(cases):04d}-{name}"})
            kept += 1
        if kept < count:
            raise SystemExit(f"{endpoint}/{name}: only {kept} of {count} distinct inputs")
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, required=True, help="directory; one <endpoint>.jsonl each is written there")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Python 3.11 is required: another version may draw other values from the same seed")
    routes = endpoints(with_lean=False)
    if sorted(routes) != sorted(SCENARIOS):
        raise SystemExit(f"endpoints without scenarios, or the reverse: {sorted(set(routes) ^ set(SCENARIOS))}")
    total = 0
    for endpoint, route in routes.items():
        cases = generate(endpoint, route, args.seed)
        write(args.out / f"{endpoint}.jsonl", cases)
        print(f"{endpoint:22} {len(cases):4}")
        total += len(cases)
    print(f"{'total':22} {total:4}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
