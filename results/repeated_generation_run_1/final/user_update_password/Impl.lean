import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdatePassword : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let authResp := authenticate req.authorization state
    match authResp with
    | .rejected msg =>
      (Common.errorResponse .unauthorized (some "application/json") msg, state)
    | .accepted token =>
      let pwVal := req.body.get "password"
      if !pwVal.truthy then
        (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)
      else
        match pwVal.string? with
        | none =>
          (Common.errorResponse .badRequest (some "application/json") "Malformed Data", state)
        | some newPassword =>
          let targetUsername := req.username
          match findUser state targetUsername with
          | none =>
            (Common.errorResponse .badRequest (some "application/json") "User Not Found", state)
          | some _ =>
            let newState := setPassword state targetUsername newPassword
            (Common.jsonResponse .noContent (some "application/json")
              (.object [("status", .str "success"), ("Password", .str "Updated.")]), newState)

end VampiFormal.V1
