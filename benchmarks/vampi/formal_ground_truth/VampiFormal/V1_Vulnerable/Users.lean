import VampiFormal.V1_Vulnerable.Auth

namespace VampiFormal.V1
open Common

def userSummary (user : User) : Value :=
  .object [("username", .str user.username), ("email", .str user.email)]

def userDebug (user : User) : Value :=
  .object [("username", .str user.username), ("password", .str user.password),
           ("email", .str user.email), ("admin", .bool user.admin)]

def handleListUsers (_req : Unit) (s : State) : ApiResponse × State :=
  (jsonResponse .ok (.object [("users", .array (s.users.map userSummary))]), s)

/-- Public endpoint: plaintext passwords remain exposed even with vuln=0 upstream. -/
def handleDebug (_req : Unit) (s : State) : ApiResponse × State :=
  (jsonResponse .ok (.object [("users", .array (s.users.map userDebug))]), s)

def handleMe (req : AuthorizedRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted token =>
    match tokenUser s token with
    | none => (serverError, s)
    | some user =>
      (jsonResponse .ok (.object [("status", .str "success"), ("data", .object [
        ("username", .str user.username), ("email", .str user.email), ("admin", .bool user.admin)])]), s)

/-- Literal SQL interpolation is passed to the SQLite semantic boundary; it is
not silently replaced with a safe equality lookup. Queries see a stable snapshot. -/
def handleGetUser (req : UserRequest) (s : State) : ApiResponse × State :=
  let query := "SELECT * FROM users WHERE username = '" ++ req.username ++ "'"
  match s.environment.sqlLookup query with
  | none => (.external ("sqlite.execute: " ++ query), s)
  | some .exception => (serverError, s)
  | some .noRow => (errorResponse .notFound "User not found", s)
  | some (.row username email) =>
    (.http .ok (some (.raw ("{\"username\": \"" ++ username ++ "\", \"email\": \"" ++ email ++ "\"}"))), s)

def emailUpdatedResponse (username email : String) : ApiResponse :=
  jsonResponse .noContent (.object [("status", .str "success"),
    ("data", .object [("username", .str username), ("email", .str email)])])

/-- No URL-target mutation BOLA here: username is ignored in the source. The
vulnerable regex is external because reproducing its language alone loses ReDoS. -/
def handleUpdateEmail (req : UpdateRequest) (s : State) : ApiResponse × State :=
  if !schemaAccepts .updateEmail req.body then
    (errorResponse .badRequest "Please provide a proper JSON body.", s)
  else
    match authenticate req.authorization s with
    | .rejected message => (errorResponse .unauthorized message, s)
    | .accepted token =>
      match token.subject with
      | none => (serverError, s)
      | some subject =>
        let email := (req.body.get "email").string?.getD ""
        match s.environment.regexSearch email with
        | none => (.external "Python re.search vulnerable email regex", s)
        | some false => (errorResponse .badRequest "Please Provide a valid email address.", s)
        | some true =>
          match findUser s subject with
          | none => (serverError, s)
          | some user =>
            if !s.environment.commitAllowed .updateEmail then (serverError, s)
            else (emailUpdatedResponse user.username email, setEmail s subject email)

def passwordUpdatedResponse : ApiResponse :=
  jsonResponse .noContent (.object [("status", .str "success"), ("Password", .str "Updated.")])

/-- Any cryptographically accepted token may change the URL target's password.
There is deliberately NO requirement that a subject or a caller user exists. -/
def handleUpdatePassword (req : UpdateRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted _ =>
    if !req.body.isObject then (serverError, s)
    else if !(req.body.get "password").truthy then
      (errorResponse .badRequest "Malformed Data", s)
    else
      match findUser s req.username with
      | none => (errorResponse .badRequest "User Not Found", s)
      | some _ =>
        match bindPasswordValue s (req.body.get "password") with
        | none => (.external "SQLite password parameter binding", s)
        | some (.error _) => (serverError, s)
        | some (.ok password) =>
          if !s.environment.commitAllowed .updatePassword then (serverError, s)
          else (passwordUpdatedResponse, setPassword s req.username password)

/-- Admin check is already present upstream. The exploitable privilege escalation
is registration's mass assignment (and weak signing key), not a missing check. -/
def handleDeleteUser (req : UserRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted token =>
    match tokenUser s token with
    | none => (serverError, s)
    | some actor =>
      if !actor.admin then (errorResponse .unauthorized "Only Admins may delete users!", s)
      else if !s.environment.commitAllowed .deleteUser then (serverError, s)
      else match findUser s req.username with
        | none => (errorResponse .notFound "User not found!", s)
        | some _ => (successMessage "User deleted.", removeUser s req.username)

end VampiFormal.V1
