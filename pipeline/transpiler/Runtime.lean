private def signedDecimal (raw : String) : Option Int :=
  match raw.data with
    | '+' :: ds => (parseNat? (String.mk ds)).map Int.ofNat
    | _ => parseInt? raw

private def asInt64 (n : Int) : Option Int64 :=
  if -9223372036854775808 ≤ n ∧ n ≤ 9223372036854775807 then some (Int64.ofInt n) else none

private def asInt32 (n : Int) : Option Int32 :=
  if -2147483648 ≤ n ∧ n ≤ 2147483647 then some (Int32.ofInt n) else none

private def parseInt64 (raw : String) := (signedDecimal raw).bind asInt64
private def parseInt32 (raw : String) := (signedDecimal raw).bind asInt32

private def parseBool (raw : String) : Option Bool :=
  match raw.toLower with
  | "true" | "1" | "yes" | "on" => some true
  | "false" | "0" | "no" | "off" => some false
  | _ => none

private def queryDefault (raw : Option String) (fallback : String) : String :=
  match raw with
  | none | some "" => fallback
  | some x => x

private def padDigits (width n : Nat) : String :=
  String.mk (List.replicate (width - (toString n).length) '0') ++ toString n

/-- P2 encodes dates as nonnegative Unix milliseconds. Split into March-based
    400-year Gregorian eras to put leap days at the end of the year. -/
private def isoDate (millis : Nat) : String :=
  let days := millis / 86400000 + 719468
  let era := days / 146097
  let d := days % 146097
  let y := (d - d / 1460 + d / 36524 - d / 146096) / 365
  let doy := d - (365 * y + y / 4 - y / 100)
  let m := (5 * doy + 2) / 153
  let day := doy - (153 * m + 2) / 5 + 1
  let month := if m < 10 then m + 3 else m - 9
  let year := y + era * 400 + (if month ≤ 2 then 1 else 0)
  padDigits 4 year ++ "-" ++ padDigits 2 month ++ "-" ++ padDigits 2 day

private def isoUtc (ms : Nat) : String :=
  let frac := if ms % 1000 == 0 then "" else
    "." ++ String.mk (((padDigits 3 (ms % 1000)).data.reverse.dropWhile (· == '0')).reverse)
  isoDate ms ++ "T" ++ padDigits 2 (ms / 3600000 % 24) ++ ":" ++
    padDigits 2 (ms / 60000 % 60) ++ ":" ++ padDigits 2 (ms / 1000 % 60) ++ frac ++ "Z"

-- Adapted from Autoform Syntax.lean (Apache-2.0), private helper for Java String.length.
-- Copyright 2026 Autoform contributors. See third_party/Autoform.NOTICE.
private def utf16Units (s : String) : List Nat :=
  s.data.flatMap fun c =>
    let n := c.toNat
    if n < 0x10000 then [n]
    else
      let m := n - 0x10000
      [0xD800 + m / 0x400, 0xDC00 + m % 0x400]


private def isoMillis (ms : Nat) : String :=
  isoDate ms ++ "T" ++ padDigits 2 (ms / 3600000 % 24) ++ ":" ++
    padDigits 2 (ms / 60000 % 60) ++ ":" ++ padDigits 2 (ms / 1000 % 60) ++
    "." ++ padDigits 3 (ms % 1000) ++ "+00:00"
