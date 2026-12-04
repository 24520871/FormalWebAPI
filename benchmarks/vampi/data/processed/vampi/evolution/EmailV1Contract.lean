import VampiFormal.Common.State

namespace VampiFormal.Evolution
open Common

/-- Original V1 contract: only the token owner's email can change.
No URL-ownership contract is supplied in this evolution input. -/
def OriginalEmailIsolation
    (handler : UpdateRequest → State → ApiResponse × State) : Prop :=
  ∀ req s token subject,
    authenticate req.authorization s = .accepted token → token.subject = some subject →
    (handler req s).2 = s ∨ ∃ email, (handler req s).2 = setEmail s subject email

end VampiFormal.Evolution
