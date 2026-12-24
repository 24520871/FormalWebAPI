import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdateEmail (req : Common.UpdateRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  match Common.validateRequest .updateEmail (some "application/json") req.body state with
  | .error resp => (resp, state)
  | .ok () =>
    match Common.authenticate req.authorization state with
    | .rejected message => (Common.errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
      match Common.tokenUser state token with
      | none => (Common.serverError, state)
      | some user =>
        match req.body.get "email" with
        | .str email =>
          match state.environment.regexSearch email with
          | none => (ApiResponse.external "regex search", state)
          | some false =>
            (Common.errorResponse .badRequest (some "application/json")
              "Please Provide a valid email address.", state)
          | some true =>
            if state.environment.commitAllowed .updateEmail then
              let state' := Common.setEmail state user.username email
              let body : Common.Value :=
                .object [("status", .str "success"),
                  ("data", .object [("username", .str user.username), ("email", .str email)])]
              (Common.jsonResponse .noContent (some "application/json") body, state')
            else
              (ApiResponse.external "db.session.commit", state)
        | _ => (ApiResponse.external "regex search", state)

end VampiFormal.V1
