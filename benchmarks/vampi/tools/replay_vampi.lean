import VampiFormal.Validation

def main : IO Unit :=
  IO.println (Lean.Json.mkObj [
    ("handlers", VampiFormal.Validation.replayJson),
    ("header_parser", VampiFormal.Validation.headerParserJson),
    ("split_parser", VampiFormal.Validation.splitParserJson)]).compress
