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
      | .rejected msg =>
        (Common.errorResponse .unauthorized ct msg, state)
      | .accepted token =>
        match token.subject with
        | none =>
          (Common.errorResponse .unauthorized ct
            ("{ \"status\": \"fail\", \"message\": \"" ++ "{'error': 'Invalid token. Please log in again.'}" ++ "\"}"),
           state)
        | some sub =>
          match Common.findUser state sub with
          | none =>
            (Common.errorResponse .unauthorized ct
              ("{ \"status\": \"fail\", \"message\": \"" ++ "{'error': 'Invalid token. Please log in again.'}" ++ "\"}"),
             state)
          | some user =>
            let emailVal := req.body.get "email"
            let emailStr := match emailVal with
              | .str s => s
              | .null => "None"
              | .bool true => "True"
              | .bool false => "False"
              | .number coeff exp => toString coeff ++ (if exp == 0 then "" else "e" ++ toString exp)
              | .array _ => "[]"
              | .object _ => "{}"
            let regexResult := state.environment.regexSearch emailStr
            match regexResult with
            | none => (.external "regex search", state)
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
