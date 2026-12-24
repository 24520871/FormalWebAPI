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
        | none => (Common.serverError, state)
        | some newPassword =>
          -- Vulnerable: updates the password of the user identified by the URL path parameter,
          -- not the authenticated user (unauthorized password update of another user).
          match findUser state req.username with
          | none =>
            (Common.errorResponse .badRequest (some "application/json") "User Not Found", state)
          | some _ =>
            let newState := setPassword state req.username newPassword
            let body := Common.Value.object [("status", .str "success"), ("Password", .str "Updated.")]
            (Common.jsonResponse .noContent (some "application/json") body, newState)

end VampiFormal.V1
