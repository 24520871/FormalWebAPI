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
              let targetUsername :=
                match token.subject with
                | some sub => sub
                | none => ""
              let state' := Common.setPassword state targetUsername newPassword
              (Common.jsonResponse .noContent (some "application/json")
                (.object [("status", .str "success"), ("Password", .str "Updated.")]), state')

end VampiFormal.V1
