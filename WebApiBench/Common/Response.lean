import WebApiBench.Common.Json

namespace WebApiBench

/-- An HTTP response: status code, optional JSON body, and headers that matter for the API's contract
    (e.g. `location` after a 201). Header names are lower-case. -/
structure Response where
  status  : Nat
  body    : Option JVal := none
  headers : List (String × String) := []
  deriving DecidableEq, Repr, Inhabited

namespace Response

/-- Response with a status and no body. -/
def empty (status : Nat) : Response := { status }

/-- Response with a status and a JSON body. -/
def json (status : Nat) (body : JVal) : Response := { status, body := some body }

def header? (r : Response) (k : String) : Option String :=
  (r.headers.find? (·.1 == k.toLower)).map (·.2)

end Response
end WebApiBench
