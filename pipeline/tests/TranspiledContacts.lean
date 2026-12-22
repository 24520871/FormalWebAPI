import WebApiBench.HttpPatchSpring.Impl.Router

open WebApiBench WebApiBench.HttpPatchSpring

private def ada : Contact :=
  { (default : Contact) with
    id := 7
    name := "Ada"
    birthday := some 951782400000
    work := some { title := some "Dev", company := none }
    favorite := some false
    createdDateTime := some 120 }

private def bob : Contact := { (default : Contact) with id := 9, name := "Bob" }

private def initial : State :=
  { contacts := { rows := [ada, bob], nextId := 10 }, idGenerator := 9 }

private def responseAda : JVal := .obj [
  ("id", .int 7), ("name", .str "Ada"), ("birthday", .str "2000-02-29"),
  ("work", .obj [("title", .str "Dev")]), ("phones", .arr []), ("emails", .arr []),
  ("groups", .arr []), ("favorite", .bool false),
  ("createdDateTime", .str "1970-01-01T00:00:00.12Z")]

private def responseBob : JVal := .obj [
  ("id", .int 9), ("name", .str "Bob"), ("phones", .arr []),
  ("emails", .arr []), ("groups", .arr [])]

private def run (m : Method) (path : String) (s : State := initial) :=
  Impl.step s { method := m, path := path }

#guard run .get "/contacts" == (initial, Response.json 200 (.arr [responseAda, responseBob]))
#guard run .get "/contacts/7" == (initial, Response.json 200 responseAda)
#guard run .get "/contacts/+07" == (initial, Response.json 200 responseAda)
#guard run .get "/contacts/-1" == (initial, Response.empty 404)
#guard run .get "/contacts/-9223372036854775808" == (initial, Response.empty 404)
#guard run .get "/contacts/9223372036854775807" == (initial, Response.empty 404)
#guard run .get "/contacts/-9223372036854775809" == (initial, Response.empty 400)
#guard run .get "/contacts/9223372036854775808" == (initial, Response.empty 400)
#guard run .get "/contacts/abc" == (initial, Response.empty 400)
#guard run .delete "/contacts/+-7" == (initial, Response.empty 400)
#guard run .delete "/contacts/8" == (initial, Response.empty 404)

private def deleted := run .delete "/contacts/7"
#guard deleted == ({ initial with contacts := { initial.contacts with rows := [bob] } }, Response.empty 204)
#guard run .get "/contacts/7" deleted.1 == (deleted.1, Response.empty 404)
#guard run .get "/contacts" deleted.1 == (deleted.1, Response.json 200 (.arr [responseBob]))
#guard run .delete "/contacts/7" deleted.1 == (deleted.1, Response.empty 404)

-- List.remove(Object) removes only the first equal item, preserving the remaining order.
private def duplicates : State := { contacts := { rows := [ada, bob, ada] } }
#guard (run .delete "/contacts/7" duplicates).1.contacts.rows == [bob, ada]

-- Universal properties of the two generated read handlers, independent of the fixtures above.
example (s : State) (r : Request) (ps : PathParams) :
    (Impl.findContacts s r ps).1 = s := rfl

example (s : State) (r : Request) (ps : PathParams) :
    (Impl.findContact s r ps).1 = s := by
  unfold Impl.findContact
  split
  · rfl
  · dsimp only
    split <;> rfl

-- Compare found IDs and the remaining list after each delete with the JVM service.
#eval do
  let mut s := initial
  for id in ["-1", "7", "7", "9"] do
    let path := "/contacts/" ++ id
    let (_, response) := run .get path s
    let found := response.body.bind (fun j => j.fieldInt? "id")
    IO.println ((found.map toString).getD "missing")
    s := (run .delete path s).1
    IO.println (s.contacts.rows.map Contact.id)
