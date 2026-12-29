import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let vuln : Bool := true
  let username := req.username
  if vuln then
    let sqlText := "SELECT * FROM users WHERE username = '" ++ username ++ "'"
    match state.environment.sqlLookup sqlText with
    | none => (.external "sqlLookup", state)
    | some .exception => (Common.serverError, state)
    | some .noRow =>
        (Common.errorResponse .notFound (some "application/json") "User not found", state)
    | some (.row resultUsername resultEmail) =>
        let bodyText := "{\"username\": \"" ++ resultUsername ++ "\", \"email\": \"" ++ resultEmail ++ "\"}"
        (Common.jsonResponse .ok (some "application/json") (.str bodyText), state)
  else
    match Common.findUser state username with
    | none =>
        (Common.errorResponse .notFound (some "application/json") "User not found", state)
    | some user =>
        let bodyText := "{\"username\": \"" ++ user.username ++ "\", \"email\": \"" ++ user.email ++ "\"}"
        (Common.jsonResponse .ok (some "application/json") (.str bodyText), state)

end VampiFormal.V1
