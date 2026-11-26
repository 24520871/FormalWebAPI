import VampiFormal.Common.Basic

namespace VampiFormal.Common

inductive Role where
  | member | admin
  deriving Repr, BEq, DecidableEq

/-- Symbolic decoded HS256 token. `sub` need not be present: PyJWT does not
require it, and vulnerable book lookup does not inspect it. Other ill-typed
registered claims are represented by JwtObservation.invalid at the codec boundary. -/
structure Token where
  subject : Option String
  issuedAt : Option Int := none
  expiresAt : Option Int := none
  notBefore : Option Int := none
  algorithm : String := "HS256"
  signingKey : String := "random"
  errorClaim : Option String := none
  deriving Repr, BEq, DecidableEq

inductive JwtObservation where
  | decoded (token : Token)
  | invalid
  deriving Repr, BEq, DecidableEq

inductive Authentication where
  | accepted (token : Token)
  | rejected (message : String)
  deriving Repr, BEq, DecidableEq

def invalidTokenMessage : String := "Invalid token. Please log in again."
def expiredTokenMessage : String := "Signature expired. Please log in again."

/-- Source uses split(" ")[1], without checking the scheme or token count. -/
def headerToken (header : Option String) : String :=
  match header with
  | none => ""
  | some text => (splitOnChar text ' ').getD 1 ""

/-- The key is intentionally weak and public. Signed attacker-created claims
are accepted exactly like server-created claims; no session membership check. -/
def validateDecoded (now : Int) (observation : JwtObservation) : Authentication :=
  match observation with
  | .invalid => .rejected invalidTokenMessage
  | .decoded token =>
    if token.algorithm != "HS256" || token.signingKey != "random" then
      .rejected invalidTokenMessage
    else if token.issuedAt.any (fun iat => now < iat) then
      .rejected invalidTokenMessage
    else if token.notBefore.any (fun nbf => now < nbf) then
      .rejected invalidTokenMessage
    else if token.expiresAt.any (fun exp => exp ≤ now) then
      .rejected expiredTokenMessage
    else
      match token.errorClaim with
      | some message => .rejected message
      | none => .accepted token

end VampiFormal.Common
