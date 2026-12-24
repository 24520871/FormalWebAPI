import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdateEmail : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let ct : Option String := some "application/json"
    match Common.validateRequest .updateEmail ct req.body state with
    | .error errResp => (errResp, state)
    | .ok () =>
      match Common.authenticate req.authorization state with
      | .rejected msg => (Common.errorResponse .unauthorized ct msg, state)
      | .accepted token =>
        match token.subject with
        | none => (Common.serverError, state)
        | some sub =>
          match Common.findUser state sub with
          | none => (Common.serverError, state)
          | some user =>
            let emailStr := match req.body.get "email" with
              | .str s => s
              | _ => ""
            match state.environment.regexSearch emailStr with
            | none => (Common.external "regex search", state)
            | some false =>
              (Common.errorResponse .badRequest ct "Please Provide a valid email address.", state)
            | some true =>
              let newState := Common.setEmail state sub emailStr
              let respBody : Common.Value :=
                .object [("status", .str "success"),
                         ("data", .object [("username", .str user.username),
                                           ("email", .str emailStr)])]
              (Common.jsonResponse .noContent ct respBody, newState)

end VampiFormal.V1
