import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdatePassword : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let resp := Common.authenticate req.authorization state
    match resp with
    | .rejected message =>
      (Common.errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
      let passwordVal := req.body.get "password"
      if passwordVal.truthy then
        -- vuln = 1: unauthorized update of password of another user
        match Common.findUser state req.username with
        | some _ =>
          let passwordStr := passwordVal.string?.getD ""
          let newState := Common.setPassword state req.username passwordStr
          (Common.jsonResponse .noContent (some "application/json")
            (.object [("status", .str "success"), ("Password", .str "Updated.")]), newState)
        | none =>
          (Common.errorResponse .badRequest (some "application/json") "User Not Found", state)
      else
        (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)

end VampiFormal.V1
