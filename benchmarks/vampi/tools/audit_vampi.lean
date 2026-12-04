import VampiFormal

open Lean Elab Command

set_option maxHeartbeats 2000000 in
run_cmd do
  let env ← getEnv
  let allowed : List Name := [`propext, `Classical.choice, `Quot.sound]
  let mut checked := 0
  let mut theorems := 0
  for (name, info) in env.constants.toList do
    if (`VampiFormal).isPrefixOf name && !info.isUnsafe then
      match info with
      | .axiomInfo _ => throwError "Project axiom is forbidden: {name}"
      | .thmInfo _ => theorems := theorems + 1
      | _ => pure ()
      let (_, dependencies) := ((CollectAxioms.collect name).run env).run {}
      for dependency in dependencies.axioms do
        unless allowed.contains dependency do
          throwError "Forbidden dependency {dependency} in {name}"
      checked := checked + 1
  logInfo m!"PASS: audited {checked} kernel-safe project declarations ({theorems} theorem declarations); only standard Lean axioms allowed."

#print axioms VampiFormal.Properties.patchedPasswordOwnerOnly
#print axioms VampiFormal.Properties.patchedPasswordCrossAccountDenied
#print axioms VampiFormal.Properties.vulnerableEmailIsolation
#print axioms VampiFormal.Properties.patchedEmailIsolation
#print axioms VampiFormal.Properties.patchedEmailPathOwnerOnly
#print axioms VampiFormal.Properties.patchedRegisterNoAdmin
#print axioms VampiFormal.Properties.vulnerableDeleteAdminOnly
#print axioms VampiFormal.Properties.patchedBookOwnerOnly
#print axioms VampiFormal.Properties.vulnerablePasswordNotOwnerOnly
#print axioms VampiFormal.Properties.vulnerableRegisterNotSafe
#print axioms VampiFormal.Properties.vulnerableBookNotOwnerOnly
#print axioms VampiFormal.Properties.vulnerablePrivilegeEscalationTrace
