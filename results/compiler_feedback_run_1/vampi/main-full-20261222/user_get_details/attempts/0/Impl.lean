import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (request : Common.UserRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  let queryText := "SELECT * FROM users WHERE username = '" ++ request.username ++ "'"
  match state.environment.sqlLookup queryText with
  | none => (.external "db.session.execute(text(...)).fetchone()", state)
  | some .exception => (serverError, state)
  | some .noRow => (errorResponse .notFound (some "application/json") "User not found", state)
  | some (.row username email) =>
      (.http .ok (some "application/json")
        (some (.raw ("{\"username\": \"" ++ username ++ "\", \"email\": \"" ++ email ++ "\"}"))),
       state)

end VampiFormal.V1
