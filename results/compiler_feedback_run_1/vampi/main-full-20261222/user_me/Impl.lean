import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleMe (request : Common.AuthorizedRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  -- `token_validator(request.headers.get('Authorization'))`
  match Common.authenticate request.authorization state with
  | .rejected message =>
      -- `Response(error_message_helper(resp), 401, mimetype="application/json")`
      (Common.errorResponse .unauthorized (some "application/json") message, state)
  | .accepted token =>
      -- `user = User.query.filter_by(username=resp['sub']).first()`
      -- A missing `sub` claim (KeyError) or an unknown subject (AttributeError on
      -- `user.username`) is an uncaught exception, not a 4xx.
      match Common.tokenUser state token with
      | none => (Common.serverError, state)
      | some user =>
          let payload : Common.Value :=
            .object
              [("status", .str "success"),
               ("data",
                .object
                  [("username", .str user.username),
                   ("email", .str user.email),
                   ("admin", .bool user.admin)])]
          (Common.jsonResponse .ok (some "application/json") payload, state)


end VampiFormal.V1
