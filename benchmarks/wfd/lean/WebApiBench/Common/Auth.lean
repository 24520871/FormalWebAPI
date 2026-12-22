import WebApiBench.Common.Request

/-! Authentication and authorization, shared by Spec and Impl so that 401 / 403 / ownership (BOLA)
properties can be stated against the same notions the implementation uses.

* A `Principal` is the authenticated user: an id (the key of the user row, if any), a name and roles.
* `Sessions` maps credentials (`Request.token`) to principals. Logging in / out = updating it.
* Roles may be stored with or without Spring's `ROLE_` prefix; `hasRole "USER"` and `hasRole "ROLE_USER"`
  both match either form. -/

namespace WebApiBench

structure Principal where
  id    : Nat
  name  : String := ""
  roles : List String := []
  deriving DecidableEq, Repr, Inhabited

namespace Principal

/-- Role names equal up to Spring's `ROLE_` prefix. Uses only `==` and `++` so that `decide` can evaluate it
    in the kernel (`String.startsWith` / `drop` do not reduce there). -/
def sameRole (a b : String) : Bool := a == b || a == "ROLE_" ++ b || "ROLE_" ++ a == b

def hasRole (p : Principal) (role : String) : Bool := p.roles.any (sameRole · role)

def hasAnyRole (p : Principal) (roles : List String) : Bool := roles.any p.hasRole

end Principal

structure Sessions where
  byToken : List (String × Principal) := []
  deriving DecidableEq, Repr, Inhabited

namespace Sessions

def lookup? (s : Sessions) (tok : String) : Option Principal := (s.byToken.find? (·.1 == tok)).map (·.2)

/-- Add (or replace) the session for `tok`. -/
def login (s : Sessions) (tok : String) (p : Principal) : Sessions :=
  { byToken := (tok, p) :: s.byToken.filter (·.1 != tok) }

def logout (s : Sessions) (tok : String) : Sessions := { byToken := s.byToken.filter (·.1 != tok) }

end Sessions

/-- The principal of a request: its token looked up in the sessions (`none` = unauthenticated). -/
def authenticate (s : Sessions) (r : Request) : Option Principal := r.token.bind s.lookup?

end WebApiBench
