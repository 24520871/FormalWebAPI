"""Proof checker evaluator to verify Lean 4 files do not contain 'sorry'."""
import re
from pathlib import Path

def contains_sorry(lean_code: str) -> bool:
    # Match standalone 'sorry' token
    pattern = r"\bsorry\b"
    return bool(re.search(pattern, lean_code))

def verify_proof_file(file_path: Path) -> bool:
    content = file_path.read_text(encoding="utf-8")
    has_sorry = contains_sorry(content)
    if has_sorry:
        print(f"[Proof Checker] Incomplete proof found (contains `sorry`): {file_path}")
        return False
    print(f"[Proof Checker] Valid proof structure (no `sorry`): {file_path}")
    return True

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        verify_proof_file(Path(sys.argv[1]))
    else:
        print("Usage: python proof_checker.py <path_to_lean_file>")
