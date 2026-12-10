import Lean.Data.Json

open Lean
namespace SrcfaVampi

structure Request where
  body : Json
  target : String
  vulnerable : Bool
  auth : Json
  schemaError : Option String
  emailMatches : Bool
  draws : List Int
  deriving FromJson

structure Observation where
  status : Option Int
  body : Json
  body_kind : String
  headers : Json
  exception : Option String
  state : Json
  deriving ToJson

def field (j : Json) (key : String) : Json := j.getObjValD key
def text (j : Json) : String := j.getStr?.toOption.getD ""
def integer (j : Json) : Int := j.getInt?.toOption.getD 0
def items (j : Json) : List Json := j.getArr?.toOption.getD #[] |>.toList
def object (pairs : List (String × Json)) : Json := Json.mkObj pairs
def array (values : List Json) : Json := Json.arr values.toArray
def has (j : Json) (key : String) : Bool := j.getObjVal? key |>.isOk

def setField (j : Json) (key : String) (value : Json) : Json :=
  match j with
  | .obj fields => .obj (fields.insert compare key value)
  | _ => object [(key, value)]

def truthy (j : Json) : Bool :=
  match j with
  | .null => false
  | .bool value => value
  | .num n => n.mantissa != 0
  | .str value => !value.isEmpty
  | .arr values => !values.isEmpty
  | .obj .leaf => false
  | .obj _ => true

def users (s : Json) : List Json := items (field s "users")
def books (s : Json) : List Json := items (field s "books")
def findUser (s : Json) (name : String) : Option Json :=
  (users s).find? (fun u => text (field u "username") == name)
def findUserId (s : Json) (id : Json) : Option Json :=
  (users s).find? (fun u => field u "id" == id)
def replaceUsers (s : Json) (rows : List Json) : Json := setField s "users" (array rows)
def replaceBooks (s : Json) (rows : List Json) : Json := setField s "books" (array rows)
def updateUser (s : Json) (name key : String) (value : Json) : Json :=
  replaceUsers s ((users s).map fun u => if text (field u "username") == name then setField u key value else u)

def reply (status : Int) (body state : Json) : Observation :=
  { status := some status, body := if status == 204 then .null else body,
    body_kind := if status == 204 then "empty" else "json",
    headers := object [("Content-Type", .str "application/json")], exception := none, state := state }

def failure (status : Int) (message : String) (state : Json) : Observation :=
  reply status (object [("status", .str "fail"), ("message", .str message)]) state

def raised (category : String) (state : Json) : Observation :=
  { status := none, body := .null, body_kind := "exception", headers := object [],
    exception := some category, state := state }

def authError (request : Request) : Option String :=
  (request.auth.getObjVal? "error" >>= Json.getStr?).toOption

def subject (request : Request) : Option String :=
  (request.auth.getObjVal? "sub" >>= Json.getStr?).toOption

end SrcfaVampi
