namespace WebApiBench

/-- Generic server state: a key-value store of records plus registered users (token -> user id).
    Individual APIs may define richer state in their own Spec/Impl; this is the shared base.

    LEGACY (pipeline v1 only): kept unchanged because the v1 prompts (`spec_writer/v1`, `impl_translator/v1`)
    refer to it and are used for the baseline run. Pipeline v2 gives every sample its own `State` in the
    generated `Types.lean`, built from `Table`, `Sessions` and `Oracle` (see docs/translation-design.md). -/
structure State where
  users   : List (String × Nat) := []
  records : List (Nat × Nat × String) := []   -- (record id, owner user id, payload)
  nextId  : Nat := 0
  deriving Repr

end WebApiBench
