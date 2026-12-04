import VampiFormal.Common.Basic

namespace VampiFormal.V1
open Common

/-- The exact vulnerable email regex in `api_views/users.py:145`. -/
def vulnerableEmailRegex : String :=
  "^([0-9a-zA-Z]([-.\\w]*[0-9a-zA-Z])*@{1}([0-9a-zA-Z][-\\w]*[0-9a-zA-Z]\\.)+[a-zA-Z]{2,9})$"

/-- Abstract backtracking proxy for a local part of length `n`: the number of
ways to split the run into non-empty blocks accepted by `([-.\\w]*[0-9a-zA-Z])*`.
A concrete regex engine must confirm that it explores these prefixes. -/
def localPartPartitions : Nat → Nat
  | 0 => 1
  | n + 1 => 2 * localPartPartitions n

theorem localPartPartitions_succ (n : Nat) :
    localPartPartitions (n + 1) = 2 * localPartPartitions n := rfl

theorem localPartPartitions_eq_two_pow (n : Nat) :
    localPartPartitions n = 2 ^ n := by
  induction n with
  | zero => rfl
  | succ n ih =>
    rw [localPartPartitions_succ, ih, Nat.pow_succ]
    exact Nat.mul_comm _ _

/-- Input family used by a replay/timing adapter: `n` alphanumerics followed by
`@`. The vulnerable regex explores the local-part partitions before failing. -/
def attackLocalPart (n : Nat) : String :=
  String.mk (List.replicate n 'a')

def attackEmail (n : Nat) : String :=
  attackLocalPart n ++ "@"

/-- Cost proxy: the model is exponential in the local-part length. -/
def vulnerableRegexCost (n : Nat) : Nat :=
  localPartPartitions n

theorem vulnerableRegexCost_eq_two_pow (n : Nat) :
    vulnerableRegexCost n = 2 ^ n :=
  localPartPartitions_eq_two_pow n

end VampiFormal.V1
