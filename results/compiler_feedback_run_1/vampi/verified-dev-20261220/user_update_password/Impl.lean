import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdatePassword (req : Common.UpdateRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let auth := Common.authenticate req.authorization state
  match auth with
  | .rejected message =>
      (Common.errorResponse .unauthorized message, state)
  | .accepted _token =>
      let passwordVal := req.body.get "password"
      if !passwordVal.truthy then
        (Common.errorResponse .badRequest "Malformed Data", state)
      else
        match Common.bindPasswordValue state passwordVal with
        | none =>
            (Common.serverError, state)
        | .some (.error _) =>
            (Common.serverError, state)
        | .some (.ok pw) =>
            match Common.findUser state req.username with
            | .none =>
                (Common.errorResponse .badRequest "User Not Found", state)
            | .some _ =>
                let state' := Common.setPassword state req.username pw
                let body := Common.Value.object [("status", .str "success"), ("Password", .str "Updated.")]
                (Common.jsonResponse .noContent body, state')
end VampiFormal.V1
