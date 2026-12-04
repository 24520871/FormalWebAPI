/-! Non-determinism as data. Code that reads the clock, a random generator or `UUID.randomUUID` takes the
value from an `Oracle` stored in the state, so `step` stays a pure function and a trace can fix the
values the real server produced.

* `now` is the current time in epoch milliseconds; it only changes when the model of a request says so
  (e.g. a trace replay sets it per request). Use `tick` to advance it.
* `randoms` / `uuids` are consumed from the front; when exhausted, `0` / `""` is returned.
  Record the choice as an `-- ASSUMPTION:` in the translation. -/

namespace WebApiBench

structure Oracle where
  now     : Nat := 0
  randoms : List Nat := []
  uuids   : List String := []
  deriving DecidableEq, Repr, Inhabited

namespace Oracle

def nextRandom (o : Oracle) : Nat × Oracle :=
  match o.randoms with
  | x :: xs => (x, { o with randoms := xs })
  | [] => (0, o)

/-- A random number in `[0, bound)` (`0` if `bound = 0`). -/
def nextBelow (o : Oracle) (bound : Nat) : Nat × Oracle :=
  let (x, o') := o.nextRandom
  (if bound = 0 then 0 else x % bound, o')

def nextUuid (o : Oracle) : String × Oracle :=
  match o.uuids with
  | x :: xs => (x, { o with uuids := xs })
  | [] => ("", o)

def tick (o : Oracle) (ms : Nat) : Oracle := { o with now := o.now + ms }

end Oracle
end WebApiBench
