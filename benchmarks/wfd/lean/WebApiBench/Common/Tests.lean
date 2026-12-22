import WebApiBench.Common
import WebApiBench.Common.JsonParse

/-! Checks for the shared infrastructure. Built by `lake build` (and CI): a failing `check` makes the
build fail. The small `Row`/`Db` types below are test fixtures, not part of any dataset sample. -/

namespace WebApiBench.Tests
open WebApiBench

def check (name : String) (b : Bool) : IO Unit :=
  unless b do throw (IO.userError s!"Common test failed: {name}")

-- ---------------------------------------------------------------- Json
def sample : JVal := .obj [("id", .int 7), ("title", .str "hello"), ("tags", .arr [.str "a"]), ("ok", .bool true)]

example : sample.fieldInt? "id" = some 7 := by decide
example : sample.fieldStr? "missing" = none := by decide
example : (sample.setField "id" (.int 8)).fieldInt? "id" = some 8 := by decide
example : (sample.removeField "title").hasField "title" = false := by decide
example : JVal.int 3 = JVal.num 3 0 := rfl

#eval do
  check "json parse/render round trip" <|
    (JVal.parse "{\"a\":1,\"b\":[true,null,\"x\"],\"c\":2.5}").toOption ==
      some (JVal.obj [("a", .int 1), ("b", .arr [.bool true, .null, .str "x"]), ("c", .num 25 1)])
  check "json render" <| JVal.render (.obj [("a", .int 1)]) == "{\"a\":1}"

-- ---------------------------------------------------------------- Route
-- kernel-reducible (needed for proofs about `step` on concrete paths)
example : Route.matchPath "/api/project/{code}" "/api/project/ABC123" = some [("code", "ABC123")] := by decide
example : Route.matchPath "/api/project/{code}" "/api/problem/X" = none := by decide
example : Route.segments "/a//b/" = ["a", "b"] := by decide
example : Route.paramName? "{id:[0-9]+}" = some "id" := by decide
example : parseNat? "042" = some 42 := by decide
example : parseNat? "4x" = none := by decide
example : parseNat? "" = none := by decide
example : parseInt? "-7" = some (-7) := by decide
example : PathParams.getNat? [("id", "12")] "id" = some 12 := by decide

#eval do
  check "match template" <| Route.matchPath "/api/project/{code}" "/api/project/ABC123" == some [("code", "ABC123")]
  check "match two params" <|
    Route.matchPath "/api/albums/{id}/photos/{pid:[0-9]+}" "/api/albums/3/photos/9" == some [("id", "3"), ("pid", "9")]
  check "literal mismatch" <| Route.matchPath "/api/project/{code}" "/api/problem/X" == none
  check "length mismatch" <| Route.matchPath "/api/project" "/api/project/X" == none
  check "slashes ignored" <| Route.matchPath "/contacts/" "contacts" == some []
  check "query" <| Route.parseQuery "page=2&size=30&q=a=b" == [("page", "2"), ("size", "30"), ("q", "a=b")]

-- ---------------------------------------------------------------- Table
structure Row where
  id : Nat
  owner : Nat
  title : String
  deriving DecidableEq, Repr

instance : AutoId Row where
  key := Row.id
  withId r i := { r with id := i }

def t0 : Table Row := {}
def t1 : Table Row := (t0.insertAuto ⟨0, 1, "a"⟩).1
def t2 : Table Row := (t1.insertAuto ⟨0, 2, "b"⟩).1

example : t2.count = 2 := by decide
example : (t2.findByKey? 2).map (·.title) = some "b" := by decide
example : (t2.save ⟨2, 2, "b2"⟩).1.findByKey? 2 = some ⟨2, 2, "b2"⟩ := by decide
example : ((t2.save ⟨0, 3, "c"⟩).2).id = 3 := by decide
example : (t2.deleteByKey 1).findByKey? 1 = none := by decide
example : (t2.deleteByKey 1).nextId = 3 := by decide
example : (t2.findBy (·.owner == 2)).length = 1 := by decide
example : (t2.update ⟨9, 9, "z"⟩) = t2 := by decide
example : ((t2.upsert ⟨9, 9, "z"⟩).rows.map (·.id)) = [1, 2, 9] := by decide

-- ---------------------------------------------------------------- Auth
def alice : Principal := { id := 1, name := "alice", roles := ["ROLE_USER"] }
def sess : Sessions := (Sessions.login {} "tok-a" alice)

example : alice.hasRole "USER" = true := by decide
example : alice.hasAnyRole ["ADMIN", "ROLE_USER"] = true := by decide
example : alice.hasRole "ADMIN" = false := by decide

#eval do
  check "authenticate ok" <| authenticate sess { method := .get, path := "/", token := some "tok-a" } == some alice
  check "authenticate none" <| authenticate sess { method := .get, path := "/" } == none
  check "logout" <| authenticate (sess.logout "tok-a") { method := .get, path := "/", token := some "tok-a" } == none

-- ---------------------------------------------------------------- Oracle
example : (Oracle.nextBelow { randoms := [17, 4] } 10).1 = 7 := by decide
example : (Oracle.nextUuid {}).1 = "" := by decide

-- ---------------------------------------------------------------- dispatch (a toy API)
structure Db where
  rows : Table Row := {}
  sessions : Sessions := sess
  deriving Repr

def getRow (s : Db) (_ : Request) (ps : PathParams) : Db × Response :=
  match (ps.get? "id").bind String.toNat? with
  | none => (s, Response.empty Status.badRequest)
  | some i =>
    match s.rows.findByKey? i with
    | none => (s, Response.empty Status.notFound)
    | some r => (s, Response.json Status.ok (.obj [("id", .int r.id), ("title", .str r.title)]))

def postRow (s : Db) (r : Request) (_ : PathParams) : Db × Response :=
  match authenticate s.sessions r, r.body.bind (·.fieldStr? "title") with
  | none, _ => (s, Response.empty Status.unauthorized)
  | some _, none => (s, Response.empty Status.badRequest)
  | some p, some t =>
    let (rows, row) := s.rows.insertAuto ⟨0, p.id, t⟩
    ({ s with rows }, Response.json Status.created (.obj [("id", .int row.id)]))

def patchJson (s : Db) (_ : Request) (_ : PathParams) : Db × Response := (s, Response.empty 291)
def patchMerge (s : Db) (_ : Request) (_ : PathParams) : Db × Response := (s, Response.empty 292)

def routes : List (Route Db) :=
  [{ method := .get, path := "/rows/{id}", handler := getRow },
   { method := .post, path := "/rows", handler := postRow },
   { method := .patch, path := "/rows/{id}", consumes := ["application/json-patch+json"], handler := patchJson },
   { method := .patch, path := "/rows/{id}", consumes := ["application/merge-patch+json"], handler := patchMerge }]

def step : Db → Request → Db × Response := Route.dispatch routes

-- dispatch decided in the kernel
example : (step {} { method := .delete, path := "/rows/1" }).2.status = 405 := by decide
example : (step {} { method := .get, path := "/nope" }).2.status = 404 := by decide
example : (step {} { method := .post, path := "/rows", body := some (.obj []) }).2.status = 401 := by decide
-- same method and path, chosen by media type (Spring `consumes`); no match -> 415
example : (step {} { method := .patch, path := "/rows/1", contentType := some "application/json-patch+json" }).2.status = 291 := by decide
example : (step {} { method := .patch, path := "/rows/1", contentType := some "application/merge-patch+json" }).2.status = 292 := by decide
example : (step {} { method := .patch, path := "/rows/1", contentType := some "text/plain" }).2.status = 415 := by decide
example : (step {} { method := .patch, path := "/rows/1" }).2.status = 415 := by decide

#eval do
  let s0 : Db := {}
  let (s1, r1) := step s0 { method := .post, path := "/rows", token := some "tok-a", body := some (.obj [("title", .str "x")]) }
  check "post 201" <| r1.status == 201
  let (_, r2) := step s1 { method := .get, path := "/rows/1" }
  check "get 200" <| r2.status == 200 && (r2.body.bind (·.fieldStr? "title")) == some "x"
  check "get 404" <| (step s1 { method := .get, path := "/rows/5" }).2.status == 404
  check "get 400" <| (step s1 { method := .get, path := "/rows/x" }).2.status == 400
  check "post 401" <| (step s0 { method := .post, path := "/rows", body := some (.obj []) }).2.status == 401
  check "405" <| (step s0 { method := .delete, path := "/rows/1" }).2.status == 405
  check "404 route" <| (step s0 { method := .get, path := "/nope" }).2.status == 404

end WebApiBench.Tests
