import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdateEmail : Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let ct : Option String := some "application/json"
    match Common.validateRequest .updateEmail ct req.body state with
    | .error err => (err, state)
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
            let emailVal := req.body.get "email"
            let emailStr := match emailVal with
              | .str s => s
              | _ => ""
            let regexResult := state.environment.regexSearch emailStr
            match regexResult with
            | none => (Common.external "regexSearch", state)
            | some matched =>
              if matched then
                let newState := if state.environment.commitAllowed .updateEmail
                  then Common.setEmail state sub emailStr
                  else state
                let respBody : Common.Value :=
                  .object [("status", .str "success"),
                    ("data", .object [("username", .str user.username), ("email", .str emailStr)])]
                (Common.jsonResponse .noContent ct respBody, newState)
              else
                (Common.errorResponse .badRequest ct "Please Provide a valid email address.", state)

end VampiFormal.V1
