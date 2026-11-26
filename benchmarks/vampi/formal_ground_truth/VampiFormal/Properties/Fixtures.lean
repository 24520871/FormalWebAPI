import VampiFormal.Properties.Invariants

namespace VampiFormal.Properties
open Common

/-- Symbolic names stand for actual HS256 encodings in the source replay.
They do not imply unforgeability; the key is deliberately known. -/
def fixtureToken (username : String) : Token :=
  { subject := some username, issuedAt := some 1000, expiresAt := some 1060 }

/-- A finite observation environment. Unobserved operations remain `external`.
Source replay in tools/verify_vampi.py checks the concrete regex/SQL observations. -/
def fixtureEnvironment : Environment := {
  now := 1000
  decodeJwt := fun raw =>
    if raw == "name1-token" then .decoded (fixtureToken "name1")
    else if raw == "name2-token" then .decoded (fixtureToken "name2")
    else if raw == "admin-token" || raw == "forged-admin-token" then .decoded (fixtureToken "admin")
    else if raw == "attacker-token" then .decoded (fixtureToken "attacker")
    else if raw == "stale-token" then .decoded (fixtureToken "deleted-user")
    else if raw == "no-sub-token" then .decoded { issuedAt := some 1000, expiresAt := some 1060, subject := none }
    else if raw == "expired-token" then .decoded { (fixtureToken "name1") with expiresAt := some 999 }
    else .invalid
  encodeJwt := fun token => token.subject.map (fun subject => .ok (subject ++ "-token"))
  regexSearch := fun email =>
    if email == "new@mail.com" || email == "mail1@mail.com" then some true
    else if email == "not-an-email" then some false
    else none
  sqlLookup := fun query =>
    if query == "SELECT * FROM users WHERE username = 'name1'" ||
       query == "SELECT * FROM users WHERE username = '' OR 1=1 --'" then
      some (.row "name1" "mail1@mail.com")
    else if query == "SELECT * FROM users WHERE username = 'missing'" then some .noRow
    else none
  validationError := fun schema value =>
    if value == .object [] then some ("'" ++ schema.requiredFields.head! ++ "' is a required property")
    else none
  bindPassword := fun value =>
    match value with
    | .str text => some (.ok text)
    | .bool true => some (.ok "1")
    | .bool false => some (.ok "0")
    | .number coefficient 0 => some (.ok (toString coefficient))
    | .array _ => some (.error "SQLite cannot bind a list")
    | .object _ => some (.error "SQLite cannot bind a dict")
    | _ => none
  commitAllowed := fun _ => true }

def fixtureState : State := initState fixtureEnvironment

def fixtureCaller : User :=
  { id := 1, username := "name1", password := "pass1", email := "mail1@mail.com" }

def passwordAttack : UpdateRequest := {
  authorization := some "Bearer name1-token"
  username := "name2"
  body := .object [("password", .str "stolen")] }

def emailMismatch : UpdateRequest := {
  authorization := some "Bearer name1-token"
  username := "name2"
  body := .object [("email", .str "new@mail.com")] }

def bookAttack : BookRequest := {
  authorization := some "Bearer name1-token"
  title := "bookTitle85" }

def massAssignment : BodyRequest := {
  body := .object [("username", .str "attacker"), ("password", .str "chosen"),
                  ("email", .str "a@mail.com"), ("admin", .bool true)] }

def attackerLogin : BodyRequest := {
  body := .object [("username", .str "attacker"), ("password", .str "chosen")] }

def attackerDelete : UserRequest := {
  authorization := some "Bearer attacker-token"
  username := "name2" }

/-- Query an observable response field without requiring a JSON equality oracle. -/
def firstPublicUserField (response : ApiResponse) (field : String) : Value :=
  match response.body with
  | some (.json value) =>
    match value.get "users" with
    | .array (user :: _) => user.get field
    | _ => .null
  | _ => .null

end VampiFormal.Properties
