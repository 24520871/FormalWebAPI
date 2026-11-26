import VampiFormal.Properties.Invariants

open Lean Elab Command

/- Regression check on the actual transitive import environment, not just text
matching import lines. All VAmPI dependencies must be common types/views or the
contracts themselves; V1, V2, fixtures and reference proofs are evaluator inputs. -/
run_cmd do
  let env ← getEnv
  for moduleName in env.header.moduleNames do
    if (`VampiFormal).isPrefixOf moduleName &&
        moduleName != `VampiFormal.Properties.Invariants &&
        !(`VampiFormal.Common).isPrefixOf moduleName then
      throwError "Property input imports version-specific or evaluator module: {moduleName}"
  for (name, _) in env.constants.toList do
    if (`VampiFormal.V1).isPrefixOf name || (`VampiFormal.V2).isPrefixOf name then
      throwError "Property input exposes a model or patch declaration: {name}"
  for name in [`VampiFormal.Properties.PasswordOwnerOnly,
               `VampiFormal.Properties.EmailIsolation,
               `VampiFormal.Properties.DeleteAdminOnly,
               `VampiFormal.Properties.RegisterNoAdmin,
               `VampiFormal.Properties.BookOwnerOnly,
               `VampiFormal.Properties.DebugPublicOnly] do
    unless env.contains name do
      throwError "Missing property declaration: {name}"
  logInfo "PASS: property input exposes common definitions/contracts only; no V1/V2 models or reference proofs loaded."
