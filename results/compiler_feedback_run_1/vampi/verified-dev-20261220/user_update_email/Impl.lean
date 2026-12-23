import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleUpdateEmail (req : Common.UpdateRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  -- Step 1: JSON schema validation (before authentication, matching source order)
  -- The Python handler catches ALL exceptions from jsonschema.validate and returns
  -- a fixed message "Please provide a proper JSON body.", never using exc.message.
  if Common.schemaAccepts .updateEmail req.body then
    -- Step 2: Token authentication
    match Common.authenticate req.authorization state with
    | .rejected msg => (Common.errorResponse .unauthorized msg, state)
    | .accepted token =>
      -- Step 3: Look up user by token subject (resp['sub']), not by URL username
      match token.subject with
      | none =>
        (Common.serverError, state)
      | some sub =>
        match Common.findUser state sub with
        | none =>
          (Common.serverError, state)
        | some user =>
          -- Step 4: Extract email from request body via .get('email')
          let emailVal := req.body.get "email"
          let emailStr := match emailVal with
            | .str s => s
            | .null => "None"
            | .bool b => if b then "True" else "False"
            | .number c _ => toString c
            | .array _ => "[]"
            | .object _ => "{}"
          -- Step 5: Vulnerable regex (vuln=1): catastrophic backtracking possible
          match state.environment.regexSearch emailStr with
          | none =>
            (.external "regex search (ReDoS non-termination)", state)
          | some false =>
            (Common.errorResponse .badRequest "Please Provide a valid email address.", state)
          | some true =>
            -- Step 6: Update email on the token-subject user (subject-based, not URL-based)
            let newState := Common.setEmail state sub emailStr
            -- Step 7: Return 204 with JSON body (body stripped on wire per Flask/Werkzeug)
            let respBody : Common.Value :=
              .object [
                ("status", .str "success"),
                ("data", .object [
                  ("username", .str user.username),
                  ("email", .str emailStr)
                ])
              ]
            (Common.jsonResponse .noContent respBody, newState)
  else
    -- Schema validation failed: the bare except returns a fixed message
    (Common.errorResponse .badRequest "Please provide a proper JSON body.", state)
end VampiFormal.V1
