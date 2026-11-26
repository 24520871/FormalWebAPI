import VampiFormal.Properties.Fixtures
import VampiFormal.V1_Vulnerable.Main

/-! Executable differential-replay adapter, separate from the API models.
Rendering fails explicitly on excessive JSON depth; it never truncates a body. -/
namespace VampiFormal.Validation
open Common Properties Lean

def renderValue : Nat → Value → Except String Lean.Json
  | 0, _ => .error "JSON rendering depth exceeded"
  | fuel + 1, value =>
    match value with
    | .null => .ok .null
    | .bool b => .ok (.bool b)
    | .str text => .ok (.str text)
    | .number n exponent => Lean.Json.parse (toString n ++ "e" ++ toString exponent)
    | .array values => do
      let items ← values.mapM (renderValue fuel)
      pure (.arr items.toArray)
    | .object fields => do
      let items ← fields.mapM (fun (key, item) => do
        let json ← renderValue fuel item
        pure (key, json))
      pure (Lean.Json.mkObj items)

def renderedBody (response : ApiResponse) : Lean.Json :=
  match response.onWire.body with
  | none => .null
  | some (.raw text) => (Lean.Json.parse text).toOption.getD (Lean.Json.mkObj [("raw", .str text)])
  | some (.json value) =>
    match renderValue 64 value with
    | .ok json => json
    | .error message => Lean.Json.mkObj [("renderError", .str message)]

def renderUser (user : User) : Lean.Json := Lean.Json.mkObj [
  ("id", toJson user.id), ("username", toJson user.username), ("password", toJson user.password),
  ("email", toJson user.email), ("admin", toJson user.admin)]

def renderBook (book : Book) : Lean.Json := Lean.Json.mkObj [
  ("id", toJson book.id), ("book_title", toJson book.bookTitle),
  ("secret_content", toJson book.secretContent), ("user_id", toJson book.userId)]

def renderResult (result : ApiResponse × State) : Lean.Json := Lean.Json.mkObj [
  ("status", toJson (result.1.status.map HttpStatus.code)), ("body", renderedBody result.1),
  ("users", .arr (result.2.users.map renderUser).toArray),
  ("books", .arr (result.2.books.map renderBook).toArray)]

/-- Each V1 case is replayed against unmodified upstream Python functions. -/
def replayCases : List (String × (ApiResponse × State)) :=
  let s := fixtureState
  let emptyBody : BodyRequest := { body := .object [] }
  let badLogin : BodyRequest := { body := .object [("username", .str "name1"), ("password", .str "wrong")] }
  let missingLogin : BodyRequest := { body := .object [("username", .str "missing"), ("password", .str "wrong")] }
  let add : AddBookRequest := { authorization := some "Bearer name1-token", body := .object [("book_title", .str "fresh"), ("secret", .str "fresh secret")] }
  let delete : UserRequest := { authorization := some "Bearer admin-token", username := "name2" }
  let adminDeleted := (V1.handleDeleteUser { delete with username := "admin" } s).2
  [
    ("home", V1.handleHome () s),
    ("login_ok", V1.handleLogin { body := .object [("username", .str "name1"), ("password", .str "pass1")] } s),
    ("login_wrong", V1.handleLogin badLogin s),
    ("login_missing", V1.handleLogin missingLogin s),
    ("login_empty", V1.handleLogin emptyBody s),
    ("register_admin", V1.handleRegister massAssignment s),
    ("register_truthy_admin", V1.handleRegister { body := .object [("username", .str "attacker"), ("password", .str "chosen"), ("email", .str "a@mail.com"), ("admin", .str "false")] } s),
    ("register_duplicate_before_validation", V1.handleRegister { body := .object [("username", .str "name1")] } s),
    ("register_null", V1.handleRegister { body := .null } s),
    ("email_mismatch", V1.handleUpdateEmail emailMismatch s),
    ("email_invalid", V1.handleUpdateEmail { emailMismatch with body := .object [("email", .str "not-an-email")] } s),
    ("email_schema_before_auth", V1.handleUpdateEmail { emailMismatch with authorization := none, body := .object [] } s),
    ("email_no_auth", V1.handleUpdateEmail { emailMismatch with authorization := none } s),
    ("email_stale_subject", V1.handleUpdateEmail { emailMismatch with authorization := some "Bearer stale-token" } s),
    ("email_stale_invalid", V1.handleUpdateEmail { emailMismatch with authorization := some "Bearer stale-token", body := .object [("email", .str "not-an-email")] } s),
    ("password_bola", V1.handleUpdatePassword passwordAttack s),
    ("password_empty", V1.handleUpdatePassword { passwordAttack with body := .object [("password", .str "")] } s),
    ("password_numeric", V1.handleUpdatePassword { passwordAttack with body := .object [("password", .number 123 0)] } s),
    ("password_list", V1.handleUpdatePassword { passwordAttack with body := .object [("password", .array [.str "x"])] } s),
    ("password_no_subject", V1.handleUpdatePassword { passwordAttack with authorization := some "Bearer no-sub-token" } s),
    ("delete_non_admin", V1.handleDeleteUser { delete with authorization := some "Bearer name1-token" } s),
    ("delete_admin", V1.handleDeleteUser delete s),
    ("delete_missing", V1.handleDeleteUser { delete with username := "missing" } s),
    ("register_reuses_deleted_max_id", V1.handleRegister massAssignment adminDeleted),
    ("debug_public", V1.handleDebug () s),
    ("users_public", V1.handleListUsers () s),
    ("me", V1.handleMe { authorization := some "Bearer name1-token" } s),
    ("get_user", V1.handleGetUser { authorization := none, username := "name1" } s),
    ("get_user_missing", V1.handleGetUser { authorization := none, username := "missing" } s),
    ("get_user_sqli", V1.handleGetUser { authorization := none, username := "' OR 1=1 --" } s),
    ("book_bola", V1.handleGetBook bookAttack s),
    ("book_no_subject", V1.handleGetBook { bookAttack with authorization := some "Bearer no-sub-token" } s),
    ("book_missing", V1.handleGetBook { bookAttack with title := "missing" } s),
    ("book_expired", V1.handleGetBook { bookAttack with authorization := some "Bearer expired-token" } s),
    ("book_non_bearer_scheme", V1.handleGetBook { bookAttack with authorization := some "NotBearer name1-token ignored" } s),
    ("book_create", V1.handleAddBook add s),
    ("book_duplicate_own", V1.handleAddBook { add with body := .object [("book_title", .str "bookTitle77"), ("secret", .str "fresh secret")] } s),
    ("book_duplicate_other", V1.handleAddBook { add with body := .object [("book_title", .str "bookTitle85"), ("secret", .str "fresh secret")] } s),
    ("book_list", V1.handleListBooks () s),
    ("book_list_orphan", V1.handleListBooks () (V1.handleDeleteUser delete s).2),
    ("escalation_delete", V1.handleDeleteUser attackerDelete (V1.handleRegister massAssignment s).2),
    ("populate", V1.handlePopulate () s),
    ("populate_collision", V1.handlePopulate () { s with environment := { fixtureEnvironment with initialBookChoices := [7, 7, 8] } })
  ]

def replayJson : Lean.Json :=
  Lean.Json.mkObj (replayCases.map (fun (name, result) => (name, renderResult result)))

/-- Edge observations for the structural parser introduced during the 4.15 port.
The Python verifier compares these against Python's actual explicit-separator split. -/
def headerParserJson : Lean.Json :=
  let headers : List (Option String) := [none, some "", some "Bearer", some "Bearer ",
    some " Bearer token", some "Bearer  token", some "Bearer token ",
    some "Bearer token ignored", some "NotBearer token", some "Bearer\ttoken",
    some "Bearer tên", some "Béarér токен", some "  token"]
  .arr (headers.map (fun header => Lean.Json.mkObj [
    ("header", toJson header), ("token", toJson (headerToken header))])).toArray

def splitParserJson : Lean.Json :=
  let cases : List (String × Char) := [("", '@'), ("@", '@'), ("a@@b", '@'),
    (".a.", '.'), ("a..b.", '.'), ("tên@例子.com", '@'), ("a\tb", ' ')]
  .arr (cases.map (fun (text, separator) => Lean.Json.mkObj [
    ("text", toJson text), ("separator", toJson (String.singleton separator)),
    ("parts", toJson (splitOnChar text separator))])).toArray

end VampiFormal.Validation
