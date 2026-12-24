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
        if !passwordVal.truthy then
          (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)
        else
          match passwordVal.string? with
          | none =>
              (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)
          | some newPassword =>
              -- vuln = 1: unauthorized update of password of another user
              match Common.findUser state req.username with
              | none =>
                  (Common.errorResponse .badRequest (some "application/json") "User Not Found", state)
              | some _ =>
                  let newState := Common.setPassword state req.username newPassword
                  (Common.jsonResponse .noContent (some "application/json")
                    (.object [("status", .str "success"), ("Password", .str "Updated.")]), newState)

end VampiFormal.V1
