import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdateEmail : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    match Common.validateRequest .updateEmail (some "application/json") req.body state with
    | .error errResp => (errResp, state)
    | .ok () =>
      match Common.authenticate req.authorization state with
      | .rejected msg =>
        (Common.errorResponse .unauthorized (some "application/json")
          ("{ \"status\": \"fail\", \"message\": \"" ++ msg ++ "\"}"), state)
      | .accepted token =>
        match token.subject >>= (Common.findUser state) with
        | none => (Common.serverError, state)
        | some user =>
          let emailVal := req.body.get "email"
          let emailStr := match emailVal with
            | .str s => s
            | other => toString other
          match state.environment.regexSearch emailStr with
          | none => (Common.external "regexSearch", state)
          | some false =>
            (Common.errorResponse .badRequest (some "application/json")
              "Please Provide a valid email address.", state)
          | some true =>
            let newState := if state.environment.commitAllowed .updateEmail
              then Common.setEmail state user.username emailStr
              else state
            let respBody : Common.Value :=
              .object [("status", .str "success"),
                ("data", .object [("username", .str user.username),
                  ("email", .str emailStr)])]
            (Common.jsonResponse .noContent (some "application/json") respBody, newState)

end VampiFormal.V1
