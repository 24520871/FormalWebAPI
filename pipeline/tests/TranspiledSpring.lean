import WebApiBench.SpringRestExample.Impl.Router
open WebApiBench WebApiBench.SpringRestExample

private def initial : State :=
  { projectTable := { rows := [{ idx := 2, code := "abc123", title := "Book" }] }
    problemTable := { rows := [{ idx := 7, title := none, projectCode := "abc123" },
                                { idx := 9, title := some "Other", projectCode := "xyz999" }] } }

private def get (path : String) := Impl.step initial { method := .get, path := path }

private def problem : JVal :=
  .obj [("idx", .int 7), ("title", .null), ("problemCode", .str "abc123")]

#guard get "/api/problem/abc123" == (initial, Response.json 200 (.arr [problem]))
#guard get "/api/project/abc123" == (initial, Response.json 200
  (.obj [("idx", .int 2), ("title", .str "Book"), ("code", .str "abc123"), ("problem", .arr [problem])]))
#guard (get "/api/project/xyz999").2.status == 404
#guard (get "/api/project/ab😀c").2.status == 400
#guard (get "/api/project/ab😀cd").2.status == 404
#guard get "/api/problem/abcdef" == (initial, Response.json 501
  (.obj [("timeStamp", .str "1970-01-01T00:00:00.000+00:00"), ("message", .str "No data with this code"),
         ("details", .str "uri=/api/problem/abcdef")]))
#guard (get "/api/problem/abc").2.status == 400
