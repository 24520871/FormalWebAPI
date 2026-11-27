import VampiFormal.V1_Vulnerable.Users

namespace VampiFormal.V1
open Common

/-- A token an attacker can create once the HS256 key `random` is known. The
subject is arbitrary; the model does not require a server-issued session. -/
def attackerToken (subject : String) : Token :=
  { subject := some subject
    issuedAt := some 1000
    expiresAt := some 1060
    algorithm := "HS256"
    signingKey := "random" }

theorem weakKeyAcceptsAttackerToken (subject : String) :
    validateDecoded 1000 (.decoded (attackerToken subject)) =
      .accepted (attackerToken subject) := by
  rfl

/-- The concrete forged admin identity used by the source replay fixture. -/
def attackerAdminToken : Token :=
  attackerToken "admin"

end VampiFormal.V1
