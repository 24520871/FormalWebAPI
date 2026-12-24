namespace WebApiBench

/-- Generic server state: a key-value store of records plus registered users (token -> user id).
    Individual APIs may define richer state in their own Spec/Impl; this is the shared base.
 -/
structure State where
  users   : List (String × Nat) := []
  records : List (Nat × Nat × String) := []   -- (record id, owner user id, payload)
  nextId  : Nat := 0
  deriving Repr

end WebApiBench
