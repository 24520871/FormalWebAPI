import VampiFormal.Common.Security

namespace VampiFormal.Common

structure User where
  id : Nat
  username : String
  password : String
  email : String
  admin : Bool := false
  deriving Repr, BEq, DecidableEq

def User.role (user : User) : Role := if user.admin then .admin else .member

structure Book where
  id : Nat
  bookTitle : String
  secretContent : String
  userId : Option Nat
  deriving Repr, BEq, DecidableEq

inductive SqlResult where
  | row (username email : String)
  | noRow
  | exception
  deriving Repr, BEq, DecidableEq

inductive DbOperation where
  | register | updateEmail | updatePassword | deleteUser | addBook | populate
  deriving Repr, BEq, DecidableEq

/-- Semantic inputs from libraries, not security assumptions. A concrete adapter
must supply actual observations; `none` means outside the observed execution.
Regex observations include termination only: cost/ReDoS requires a timed model.
JWT decode supplies the cryptographic parse; claim checks remain in Lean. -/
structure Environment where
  now : Int
  tokenLifetime : Int := 60
  decodeJwt : String → JwtObservation
  encodeJwt : Token → Option (Except String String)
  /-- Argument: the subject string being tested, not the regex pattern.
  Result: whether the source's regex search finds a match in it. -/
  regexSearch : String → Option Bool
  /-- Argument: the complete SQL text exactly as the source sends it to the
  database, not a single value used in it. Result: the first row fetched. -/
  sqlLookup : String → Option SqlResult
  validationError : SchemaName → Value → Option String
  bindPassword : Value → Option (Except String String)
  commitAllowed : DbOperation → Bool
  initialBookChoices : List Nat := [77, 85, 47]

structure State where
  users : List User
  books : List Book
  nextUserId : Nat
  nextBookId : Nat
  environment : Environment

def bindPasswordValue (state : State) (value : Value) : Option (Except String String) :=
  match value with
  | .str text => some (.ok text)
  | other => state.environment.bindPassword other

def authenticate (header : Option String) (state : State) : Authentication :=
  let raw := headerToken header
  if raw.isEmpty then .rejected invalidTokenMessage
  else validateDecoded state.environment.now (state.environment.decodeJwt raw)

def findUser (state : State) (username : String) : Option User :=
  state.users.find? (fun user => user.username == username)

/-- SQLite binding before register's schema validation can coerce a non-string
username, or raise a binding error. Preserve that ordering rather than rejecting
all such requests at the schema gate. -/
def lookupUserValue (value : Value) (state : State) : Except ApiResponse (Option User) :=
  match value with
  | .null => .ok none
  | .str username => .ok (findUser state username)
  | other =>
    match state.environment.bindPassword other with
    | none => .error (.external "SQLite parameter binding")
    | some (.error _) => .error serverError
    | some (.ok username) => .ok (findUser state username)

def tokenUser (state : State) (token : Token) : Option User :=
  token.subject.bind (findUser state)

def findBook (state : State) (title : String) : Option Book :=
  state.books.find? (fun book => book.bookTitle == title)

def bookOwner (state : State) (book : Book) : Option User :=
  book.userId.bind (fun id => state.users.find? (fun user => user.id == id))

def setEmail (state : State) (username email : String) : State :=
  { state with users := state.users.map (fun user =>
      if user.username == username then { user with email := email } else user) }

def setPassword (state : State) (username password : String) : State :=
  { state with users := state.users.map (fun user =>
      if user.username == username then { user with password := password } else user) }

/-- Bulk query deletion does not run relationship cascades. SQLite INTEGER
PRIMARY KEY (without sqlite_autoincrement=True) can reuse a deleted maximum ID. -/
def removeUser (state : State) (username : String) : State :=
  let users := state.users.filter (fun user => user.username != username)
  { state with users, nextUserId := users.foldl (fun largest user => max largest user.id) 0 + 1 }

def insertUser (state : State) (username password email : String) (admin : Bool) : State :=
  { state with
    users := state.users ++ [{ id := state.nextUserId, username, password, email, admin }]
    nextUserId := state.nextUserId + 1 }

def insertBook (state : State) (title secret : String) (owner : Nat) : State :=
  { state with
    books := state.books ++ [{ id := state.nextBookId, bookTitle := title, secretContent := secret, userId := some owner }]
    nextBookId := state.nextBookId + 1 }

/-- `contentType` is the header the handler sets on its schema-error response. -/
def validateRequest (schema : SchemaName) (contentType : Option String) (body : Value) (state : State) :
    Except ApiResponse Unit :=
  if schemaAccepts schema body then .ok ()
  else match state.environment.validationError schema body with
    | some message => .error (errorResponse .badRequest contentType message)
    | none => .error (.external "jsonschema.ValidationError.message")

def initialUsers : List User :=
  [{ id := 1, username := "name1", password := "pass1", email := "mail1@mail.com" },
   { id := 2, username := "name2", password := "pass2", email := "mail2@mail.com" },
   { id := 3, username := "admin", password := "pass1", email := "admin@mail.com", admin := true }]

/-- One explicit realization of the three independent randrange(100) draws.
Collisions violate the source's globally unique title constraint. -/
def populationBooks (choices : List Nat) : Option (List Book) :=
  match choices with
  | [a, b, c] =>
    if a < 100 && b < 100 && c < 100 && a != b && a != c && b != c then
      some (([(1, a), (2, b), (3, c)] : List (Nat × Nat)).map (fun pair =>
        { id := pair.1, bookTitle := "bookTitle" ++ toString pair.2,
          secretContent := "secret for bookTitle" ++ toString pair.2, userId := some pair.1 }))
    else none
  | _ => none

/-- Standard populated fixture. `V1.populateRows` preserves partial commits
on random title collision; this initializer requires a successful realization. -/
def initState (environment : Environment) : State :=
  { users := initialUsers, books := (populationBooks [77, 85, 47]).getD [],
    nextUserId := 4, nextBookId := 4, environment }

def emptyState (environment : Environment) : State :=
  { users := [], books := [], nextUserId := 1, nextBookId := 1, environment }

def Unique {α : Type} : List α → Prop
  | [] => True
  | value :: rest => value ∉ rest ∧ Unique rest

/-- SQLite's default FK enforcement is off. Orphan books are not ruled out. -/
def WellFormed (state : State) : Prop :=
  Unique (state.users.map User.username) ∧ Unique (state.users.map User.id) ∧
  Unique (state.books.map Book.bookTitle) ∧ Unique (state.books.map Book.id) ∧
  state.nextUserId = state.users.foldl (fun largest user => max largest user.id) 0 + 1 ∧
  state.nextBookId = state.books.foldl (fun largest book => max largest book.id) 0 + 1

end VampiFormal.Common
