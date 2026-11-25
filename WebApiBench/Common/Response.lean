namespace WebApiBench

/-- A minimal HTTP response: status code and optional body. -/
structure Response where
  status : Nat
  body   : Option String := none
  deriving DecidableEq, Repr

end WebApiBench
