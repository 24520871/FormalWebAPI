import VampiFormal.Properties.Fixtures
import VampiFormal.V1_Vulnerable.JwtWeakKey

namespace VampiFormal.Properties
open Common

/-- A token signed with the public key and carrying `sub = admin` is accepted and
can delete another account. `forged-admin-token` is the symbolic encoding used
by the replay fixture; the model does not claim to implement HS256 itself. -/
theorem forgedAdminTokenDeletesUser :
    (V1.handleDeleteUser
      { authorization := some "NotBearer forged-admin-token ignored", username := "name2" }
      fixtureState).1.status = some .ok ∧
    findUser
      (V1.handleDeleteUser
        { authorization := some "NotBearer forged-admin-token ignored", username := "name2" }
        fixtureState).2 "name2" = none := by
  decide

end VampiFormal.Properties
