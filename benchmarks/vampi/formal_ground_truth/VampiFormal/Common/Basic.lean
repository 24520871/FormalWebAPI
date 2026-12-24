import Lean

namespace VampiFormal.Common

/-- Structural single-character splitting, retaining empty segments. Unlike the
well-founded library implementation, it also reduces directly in kernel proofs. -/
def splitCharParts (separator : Char) : List Char → List Char → List (List Char)
  | [], reversedPart => [reversedPart.reverse]
  | char :: rest, reversedPart =>
    if char == separator then reversedPart.reverse :: splitCharParts separator rest []
    else splitCharParts separator rest (char :: reversedPart)

def splitOnChar (text : String) (separator : Char) : List String :=
  (splitCharParts separator text.toList []).map String.mk

/-- Parsed JSON, before the controller's schema validation. Decimal numbers are
represented exactly as coefficient * 10^exponent. Non-standard NaN is out of scope. -/
inductive Value where
  | null
  | bool (value : Bool)
  | number (coefficient : Int) (exponent : Int)
  | str (value : String)
  | array (values : List Value)
  | object (fields : List (String × Value))
  deriving Repr, BEq

def Value.get (value : Value) (key : String) : Value :=
  match value with
  | .object fields => (fields.find? (fun pair => pair.1 == key)).map Prod.snd |>.getD .null
  | _ => .null

def Value.has (value : Value) (key : String) : Bool :=
  match value with
  | .object fields => fields.any (fun pair => pair.1 == key)
  | _ => false

def Value.string? : Value → Option String
  | .str value => some value
  | _ => none

def Value.isObject : Value → Bool
  | .object _ => true
  | _ => false

/-- Python truthiness, including non-boolean values of the extra `admin` field. -/
def Value.truthy : Value → Bool
  | .null => false
  | .bool b => b
  | .number n _ => n != 0
  | .str s => !s.isEmpty
  | .array xs => !xs.isEmpty
  | .object xs => !xs.isEmpty

inductive HttpStatus where
  | ok | noContent | badRequest | unauthorized | forbidden | notFound | internalServerError
  deriving Repr, BEq, DecidableEq

def HttpStatus.code : HttpStatus → Nat
  | .ok => 200
  | .noContent => 204
  | .badRequest => 400
  | .unauthorized => 401
  | .forbidden => 403
  | .notFound => 404
  | .internalServerError => 500

inductive ResponseBody where
  | json (value : Value)
  | raw (text : String)
  deriving Repr, BEq

/-- `external` is an explicitly unobserved library operation, NOT an HTTP result.
It prevents an absent SQL/regex/codec observation from becoming an invented 4xx.
`contentType` is the complete `Content-Type` header of the response the handler builds;
`none` means that the handler sets none. -/
inductive ApiResponse where
  | http (status : HttpStatus) (contentType : Option String) (body : Option ResponseBody)
  | external (operation : String)
  deriving Repr, BEq

def ApiResponse.status : ApiResponse → Option HttpStatus
  | .http status _ _ => some status
  | .external _ => none

def ApiResponse.contentType : ApiResponse → Option String
  | .http _ contentType _ => contentType
  | .external _ => none

def ApiResponse.body : ApiResponse → Option ResponseBody
  | .http _ _ body => body
  | .external _ => none

def ApiResponse.successful (response : ApiResponse) : Prop :=
  response.status = some .ok ∨ response.status = some .noContent

def jsonResponse (status : HttpStatus) (contentType : Option String) (body : Value) : ApiResponse :=
  .http status contentType (some (.json body))

/-- Preserve the source helper's unescaped string interpolation. -/
def errorResponse (status : HttpStatus) (contentType : Option String) (message : String) : ApiResponse :=
  .http status contentType (some (.raw ("{ \"status\": \"fail\", \"message\": \"" ++ message ++ "\"}")))

def successMessage (contentType : Option String) (message : String) : ApiResponse :=
  jsonResponse .ok contentType (.object [("status", .str "success"), ("message", .str message)])

/-- Uncaught Python/SQLAlchemy exception; deployment-specific HTML is not modeled. -/
def serverError : ApiResponse := .http .internalServerError none none

/-- Flask/Werkzeug removes the body on the wire for a 204 response. -/
def ApiResponse.onWire : ApiResponse → ApiResponse
  | .http .noContent contentType _ => .http .noContent contentType none
  | response => response

inductive SchemaName where
  | register | login | updateEmail | addBook
  deriving Repr, BEq, DecidableEq

def SchemaName.requiredFields : SchemaName → List String
  | .register => ["username", "password", "email"]
  | .login => ["username", "password"]
  | .updateEmail => ["email"]
  | .addBook => ["book_title", "secret"]

/-- These four source schemas contain only required string properties. They do
NOT constrain length/format or reject additional properties. -/
def schemaAccepts (schema : SchemaName) (body : Value) : Bool :=
  body.isObject && schema.requiredFields.all (fun key => (body.get key).string?.isSome)

structure BodyRequest where
  body : Value
  deriving Repr, BEq

structure AuthorizedRequest where
  authorization : Option String
  deriving Repr, BEq, DecidableEq

structure UserRequest extends AuthorizedRequest where
  username : String
  deriving Repr, BEq, DecidableEq

structure UpdateRequest extends UserRequest where
  body : Value
  deriving Repr, BEq

structure BookRequest extends AuthorizedRequest where
  title : String
  deriving Repr, BEq, DecidableEq

structure AddBookRequest extends AuthorizedRequest where
  body : Value
  deriving Repr, BEq

end VampiFormal.Common
