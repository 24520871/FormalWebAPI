import WebApiBench.Common.Json

namespace WebApiBench

/-- HTTP methods used by the benchmark APIs. -/
inductive Method where
  | get | post | put | patch | delete | head | options
  deriving DecidableEq, Repr, Inhabited

/-- An HTTP request as seen by the server.

* `path` is the path only, without the query string (e.g. `/api/project/ABC123`); see `Route.lean`.
* `query` and `headers` are lists in the order received; header names are lower-case.
* `token` is the credential the server authenticates with (bearer token, session id or cookie value),
  already extracted from the headers. `Auth.lean` maps it to a principal.
* `contentType` is the media type of the body, lower-case and without parameters
  (`application/json`, not `application/json; charset=UTF-8`). Routes may require one (`Route.consumes`).
* `body` is the parsed JSON body, if any. -/
structure Request where
  method      : Method
  path        : String
  query       : List (String × String) := []
  headers     : List (String × String) := []
  token       : Option String := none
  contentType : Option String := none
  body        : Option JVal := none
  deriving DecidableEq, Repr, Inhabited

namespace Request

/-- First value of query parameter `k`. -/
def query? (r : Request) (k : String) : Option String := (r.query.find? (·.1 == k)).map (·.2)

/-- First value of header `k` (compared lower-case). -/
def header? (r : Request) (k : String) : Option String :=
  (r.headers.find? (·.1 == k.toLower)).map (·.2)

end Request
end WebApiBench
