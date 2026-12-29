"""Build the archive for an independent session that writes the scored input generator.

It holds only what that generator may depend on: the raw app, its OpenAPI spec, manifest, DB schema, the
input format and the tools that run the *real* app. No translation, no Lean, no harness, no dev inputs,
no git history. The exact file list is printed and stored in the archive as FILES.txt.

    python package.py [--out results/raw_outputs/handoff/vampi_fuzz_package.zip]
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent
DIFF = "benchmarks/vampi/verification/differential/"
TRACKED_TREES = ["benchmarks/vampi/data/raw/vampi/VAmPI/", "benchmarks/vampi/data/processed/vampi/endpoints/",
                 "benchmarks/vampi/data/processed/vampi/schema/"]
FILES = ["benchmarks/vampi/data/processed/vampi/manifest.json"] + [
    DIFF + name for name in ("inputs.py", "oracle.py", "routes.py", "coverage_check.py", "scope.py", "excused.json",
                          "generate.py", "requirements.txt")]


def members() -> list[str]:
    tracked = subprocess.run(["git", "ls-files", *TRACKED_TREES], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
    return sorted(set(tracked + FILES))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/handoff/vampi_fuzz_package.zip")
    args = parser.parse_args()
    names = members()
    forbidden = [n for n in names if n.endswith(".lean") or "/inputs/" in n or "results/" in n]
    if forbidden:
        raise SystemExit(f"refusing to package {forbidden}")
    listing = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            data = (ROOT / name).read_bytes()
            archive.writestr(name, data)
            listing.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        archive.writestr(DIFF + "inputs/frozen/.gitkeep", b"")
        archive.write(HERE / "BRIEF.md", "BRIEF.md")
        archive.writestr("FILES.txt", "\n".join(listing) + "\n")
    print("\n".join(listing))
    print(f"{args.out}: {len(names)} files + BRIEF.md, FILES.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
