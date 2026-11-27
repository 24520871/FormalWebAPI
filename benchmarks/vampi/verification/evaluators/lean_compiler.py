"""Compile a candidate using the shared root Lake toolchain/import environment."""
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[4]

def check_compilation(lean_file_path: Path) -> bool:
    print(f"[Compiler Evaluator] Checking {lean_file_path}...")
    try:
        res = subprocess.run(
            ["lake", "env", "lean", str(lean_file_path.resolve())],
            cwd=WORKSPACE,
            capture_output=True,
            text=True
        )
        if res.returncode:
            print(res.stdout + res.stderr)
        return res.returncode == 0
    except Exception as e:
        print(f"Error executing lean compiler: {e}")
        return False

if __name__ == "__main__":
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
        success = check_compilation(path)
        print("Compilation Success:" if success else "Compilation Failed")
        raise SystemExit(0 if success else 1)
    else:
        print("Usage: python lean_compiler.py <path_to_lean_file>")
        raise SystemExit(2)
