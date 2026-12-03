namespace WebApiBench

/-- HTTP methods used by the benchmark APIs. -/
inductive Method where
  | get | post | put | patch | delete
  deriving DecidableEq, Repr

/-- A minimal HTTP request: method, path, optional bearer token, JSON-ish body as string. -/
structure Request where
  method : Method
  path   : String
  token  : Option String := none
  body   : Option String := none
  deriving DecidableEq, Repr

end WebApiBench
