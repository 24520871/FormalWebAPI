import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdatePassword : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    match Common.authenticate req.authorization state with
    | .rejected message =>
      (Common.errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
      let passwordVal := req.body.get "password"
      if passwordVal == .null then
        (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)
      else
        -- vuln = 1: unauthorized update of password of another user
        match Common.findUser state req.username with
        | none =>
          (Common.errorResponse .badRequest (some "application/json") "User Not Found", state)
        | some _ =>
          let newState :=
            match Common.bindPasswordValue state passwordVal with
            | some (.ok pw) => Common.setPassword state req.username pw
            | _ => state
          let respBody := Common.Value.object [
            ("status", Common.Value.str "success"),
            ("Password", Common.Value.str "Updated.")
          ]
          (Common.jsonResponse .noContent (some "application/json") respBody, newState)

end VampiFormal.V1
