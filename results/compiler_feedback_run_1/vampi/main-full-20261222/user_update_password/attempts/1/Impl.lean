import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdatePassword (req : Common.UpdateRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  match Common.authenticate req.authorization state with
  | .rejected message =>
      (Common.errorResponse .unauthorized "application/json" message, state)
  | .accepted _token =>
    let passwordValue := req.body.get "password"
    if !passwordValue.truthy then
      (Common.errorResponse .badRequest "application/json" "Malformed Data", state)
    else
      match Common.findUser state req.username with
      | none =>
          (Common.errorResponse .badRequest "application/json" "User Not Found", state)
      | some _user =>
        match Common.bindPasswordValue state passwordValue with
        | none =>
            (Common.external "SQLite parameter binding", state)
        | some (.error _) =>
            (Common.serverError, state)
        | some (.ok text) =>
            (Common.jsonResponse .noContent "application/json"
              (.object [("status", .str "success"), ("Password", .str "Updated.")]),
             Common.setPassword state req.username text)

end VampiFormal.V1
