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
        match token.subject with
        | none =>
          (Common.errorResponse .unauthorized (some "application/json")
            ("{ \"status\": \"fail\", \"message\": \"null\"}"), state)
        | some username =>
          match Common.findUser state username with
          | none =>
            (Common.errorResponse .unauthorized (some "application/json")
              ("{ \"status\": \"fail\", \"message\": \"null\"}"), state)
          | some user =>
            let emailVal := req.body.get "email"
            -- Schema validation guarantees `email` is a JSON string, so Python's
            -- `str(request_data.get('email'))` is the identity on this value.
            let emailStr := emailVal.string?.getD ""
            match state.environment.regexSearch emailStr with
            | some true =>
              let newState := Common.setEmail state username emailStr
              let resp := Common.jsonResponse .noContent (some "application/json")
                (.object [("status", .str "success"),
                          ("data", .object [("username", .str user.username),
                                            ("email", .str emailStr)])])
              (resp, newState)
            | some false =>
              (Common.errorResponse .badRequest (some "application/json")
                "Please Provide a valid email address.", state)
            | none =>
              (.external "regexSearch", state)

end VampiFormal.V1
