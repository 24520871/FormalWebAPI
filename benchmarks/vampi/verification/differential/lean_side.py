"""The candidate side: append one `#eval` per case to a translated Impl.lean and run it."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
C = "VampiFormal.Common."

# endpoint -> (handler, request type or None for Unit)
ENDPOINTS = {
    "home": ("handleHome", None), "database_populate": ("handlePopulate", None),
    "user_list": ("handleListUsers", None), "user_debug": ("handleDebug", None),
    "book_list": ("handleListBooks", None),
    "auth_register": ("handleRegister", "BodyRequest"), "auth_login": ("handleLogin", "BodyRequest"),
    "user_me": ("handleMe", "AuthorizedRequest"), "user_get_details": ("handleGetUser", "UserRequest"),
    "user_delete": ("handleDeleteUser", "UserRequest"),
    "user_update_email": ("handleUpdateEmail", "UpdateRequest"),
    "user_update_password": ("handleUpdatePassword", "UpdateRequest"),
    "book_create": ("handleAddBook", "AddBookRequest"), "book_get_details": ("handleGetBook", "BookRequest"),
}

SUPPORT = r'''
namespace Differential
open Lean VampiFormal.Common

partial def value : Value → Json
  | .null => Json.null
  | .bool b => Json.bool b
  | .number c e => if e < 0 then Json.num ⟨c, (-e).toNat⟩ else Json.num ⟨c * (10 : Int) ^ e.toNat, 0⟩
  | .str s => Json.str s
  | .array xs => Json.arr (xs.map value).toArray
  | .object fs => Json.mkObj (fs.map (fun p => (p.1, value p.2)))

def response (r : ApiResponse) : Json :=
  match r.onWire with
  | .external op => Json.mkObj [("external", Json.str op)]
  | .http status body => Json.mkObj ([("status", toJson status.code)] ++
      match body with
      | none => []
      | some (.json v) => [("json", value v)]
      | some (.raw s) => [("raw", Json.str s)])

def state (s : State) : Json := Json.mkObj [
  ("users", Json.arr (s.users.map (fun u => Json.mkObj [("id", toJson u.id), ("username", Json.str u.username),
    ("password", Json.str u.password), ("email", Json.str u.email), ("admin", Json.bool u.admin)])).toArray),
  ("books", Json.arr (s.books.map (fun b => Json.mkObj [("id", toJson b.id), ("book_title", Json.str b.bookTitle),
    ("secret_content", Json.str b.secretContent), ("user_id", toJson b.userId)])).toArray)]

def emit (index : Nat) (out : ApiResponse × State) : IO Unit :=
  IO.println s!"DIFF\t{index}\t{(Json.mkObj [("response", response out.1), ("state", state out.2)]).compress}"
end Differential
'''


def string(text: str) -> str:
    out = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 32 or ord(ch) == 127:
            out.append(f"\\x{ord(ch):02x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def option(item, render) -> str:
    return "none" if item is None else f"(some {render(item)})"


def integer(number: int) -> str:
    return f"({number} : Int)"


def value(item) -> str:
    v = C + "Value."
    if item is None:
        return v + "null"
    if isinstance(item, bool):
        return f"({v}bool {str(item).lower()})"
    if isinstance(item, int):
        return f"({v}number ({item}) 0)"
    if isinstance(item, str):
        return f"({v}str {string(item)})"
    if isinstance(item, list):
        return f"({v}array [{', '.join(map(value, item))}])"
    return f"({v}object [{', '.join(f'({string(k)}, {value(x)})' for k, x in item.items())}])"


def state(fixture: dict, environment: str) -> str:
    """The VAmPI `State` for a fixture given with the real column names (tables users, books)."""
    fixture = {"users": sorted(fixture.get("users", []), key=lambda r: r["id"]),
               "books": sorted(fixture.get("books", []), key=lambda r: r["id"])}
    users = ", ".join(
        f"{{ id := {u['id']}, username := {string(u['username'])}, password := {string(u['password'])}, "
        f"email := {string(u['email'])}, admin := {str(u['admin']).lower()} }}" for u in fixture["users"])
    books = ", ".join(
        f"{{ id := {b['id']}, bookTitle := {string(b['book_title'])}, secretContent := {string(b['secret_content'])}, "
        f"userId := {option(b['user_id'], str)} }}" for b in fixture["books"])
    next_user = max((u["id"] for u in fixture["users"]), default=0) + 1
    next_book = max((b["id"] for b in fixture["books"]), default=0) + 1
    return (f"{{ users := [{users}], books := [{books}], nextUserId := {next_user}, "
            f"nextBookId := {next_book}, environment := {environment} }}")


def table(argument: str, rows: list[tuple[str, str]], otherwise: str) -> str:
    body = otherwise
    for key, result in reversed(rows):
        body = f"if {argument} == {key} then {result} else {body}"
    return f"fun {argument if rows else '_'} => {body}"


def environment(case: dict, facts: dict, now: int, commit: bool) -> str:
    def token(claims: dict) -> str:
        fields = [f"subject := {option(claims.get('sub'), string)}"]
        fields += [f"{lean} := {option(claims.get(name), integer)}"
                   for name, lean in (("iat", "issuedAt"), ("exp", "expiresAt"), ("nbf", "notBefore"))]
        fields.append(f"errorClaim := {option(claims.get('error'), string)}")
        return f".decoded {{ {', '.join(fields)} }}"

    def sql(result: tuple) -> str:
        if result[0] == "row":
            return f"(some (.row {string(result[1])} {string(result[2])}))"
        return f"(some .{result[0]})"

    jwt_rows = [(string(raw), token(claims)) for raw, claims in facts["jwt"].items()]
    regex_rows = [(string(k), f"(some {str(v).lower()})") for k, v in facts["regex"].items()]
    sql_rows = [(string(k), sql(v)) for k, v in facts["sql"].items()]
    bind_rows = [(value(v), f"(some (.ok {string(r[1])}))" if r[0] == "ok" else '(some (.error "binding"))')
                 for v, r in facts["bind"]]
    validation = "none"
    for name, message in reversed(facts["schema"]):
        validation = f"if s == .{name} then some {string(message)} else {validation}"
    encode = ('fun tk => some (.ok ("JWT|" ++ tk.subject.getD "" ++ "|" ++ '
              'toString (tk.expiresAt.getD 0 - tk.issuedAt.getD 0) ++ "|" ++ tk.algorithm ++ "|" ++ tk.signingKey))')
    # Lean requires every field to start at or right of the first one, so the first goes on its own line.
    return ("{\n    " + ",\n    ".join([
        f"now := {integer(now)}", "tokenLifetime := 60",
        f"decodeJwt := {table('raw', jwt_rows, '.invalid')}",
        f"encodeJwt := {encode}",
        f"regexSearch := {table('subject', regex_rows, 'none')}",
        f"sqlLookup := {table('query', sql_rows, 'none')}",
        f"validationError := fun {'s' if facts['schema'] else '_'} _ => {validation}",
        f"bindPassword := {table('v', bind_rows, 'none')}",
        f"commitAllowed := fun _ => {str(commit).lower()}",
        f"initialBookChoices := {case.get('choices') or [77, 85, 47]}",
    ]) + " }")


def request(case: dict) -> str:
    kind = ENDPOINTS[case["endpoint"]][1]
    if kind is None:
        return "()"
    fields = []
    if kind != "BodyRequest":
        fields.append(f"authorization := {option(case.get('authorization'), string)}")
    if kind in ("UserRequest", "UpdateRequest"):
        fields.append(f"username := {string(case['params'][0])}")
    if kind == "BookRequest":
        fields.append(f"title := {string(case['params'][0])}")
    if kind in ("BodyRequest", "UpdateRequest", "AddBookRequest"):
        fields.append(f"body := {value(case.get('body'))}")
    return f"({{ {', '.join(fields)} }} : {C}{kind})"


def run(implementation: Path, evaluations: list[tuple[dict, dict, int, bool]], workdir: Path,
        timeout: float = 600) -> tuple[dict[int, dict], str]:
    """evaluations: (case, facts, now, commit). Returns {index: output} and the compiler's other messages."""
    handler = "VampiFormal.V1." + ENDPOINTS[evaluations[0][0]["endpoint"]][0]
    blocks = [implementation.read_text(encoding="utf-8"), SUPPORT]
    for index, (case, facts, now, commit) in enumerate(evaluations):
        blocks.append(f"def Differential.case{index} : {C}State :=\n  "
                      f"{state(case['fixture'], environment(case, facts, now, commit))}\n"
                      f"#eval Differential.emit {index} ({handler} {request(case)} Differential.case{index})")
    program = workdir / f"{evaluations[0][0]['endpoint']}.lean"
    program.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET"))}
    done = subprocess.run(["lake", "env", "lean", str(program)], cwd=ROOT, env=env, capture_output=True,
                          timeout=timeout)
    text = (done.stdout + done.stderr).decode("utf-8", errors="replace")
    outputs, rest = {}, []
    for line in text.split("\n"):   # bytes, split on \n only: payloads may hold \r or U+2028
        line = line.removesuffix("\r")
        if line.startswith("DIFF\t"):
            _, index, payload = line.split("\t", 2)
            outputs[int(index)] = json.loads(payload)
        else:
            rest.append(line)
    return outputs, "\n".join(rest)
