import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleMe : Common.AuthorizedRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    match Common.authenticate req.authorization state with
    | .rejected message =>
        (Common.errorResponse .unauthorized message, state)
    | .accepted token =>
        match token.subject with
        | none =>
            (Common.serverError, state)
        | some sub =>
            match Common.findUser state sub with
            | none =>
                (Common.serverError, state)
            | some user =>
                let data : Common.Value :=
                  .object [
                    ("username", .str user.username),
                    ("email", .str user.email),
                    ("admin", .bool user.admin)
                  ]
                let resp : Common.Value :=
                  .object [
                    ("status", .str "success"),
                    ("data", data)
                  ]
                (Common.jsonResponse .ok resp, state)
end VampiFormal.V1
