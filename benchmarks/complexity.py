"""Complexity of the 65 dataset endpoints, from source only (nothing is run). Writes benchmarks/complexity.csv.

complexity = 1 + decision points in the handler and in every app function it calls (libraries excluded).
Decision points: if, loop, except/catch, case, ternary, and each &&, || (and, or).
Not counted: branches hidden in library calls (e.g. Java `orElseThrow`, JPA queries), annotations.
Python scope: verification/differential/scope.py. Java scope: the call slicer wfd/scripts/jslice.py.

Level: low <= 2 < medium <= 6 < high. Lines, auth and database writes are listed next to it, not mixed in.

    python benchmarks/complexity.py
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
WFD = HERE / "wfd"
sys.path[:0] = [str(HERE / "vampi/verification/differential"), str(WFD / "scripts")]
import jslice        # noqa: E402
import scope         # noqa: E402

LOW, MEDIUM = 2, 6
JAVA_DECISION = re.compile(r"\b(?:if|for|while|catch|case)\b|&&|\|\||\?(?!\s*(?:>|,|extends\b|super\b))")
FIELDS = ["app", "method", "path", "handler", "language", "complexity", "level", "loc", "functions",
          "requires_auth", "writes_db"]


def level(complexity: int) -> str:
    return "low" if complexity <= LOW else "medium" if complexity <= MEDIUM else "high"


def yes(flag: bool) -> str:
    return "yes" if flag else "no"


def vampi() -> list[dict]:
    rows = []
    manifest = json.loads((HERE / "vampi/data/processed/vampi/manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["endpoints"]:
        found = scope.scope(entry["source"].split("VAmPI/", 1)[1], entry["function"])
        text = {f: (scope.APP / f.file).read_text(encoding="utf-8").split("\n") for f in found}
        lines = {(f.file, n) for f in found for n in range(f.node.lineno, f.node.end_lineno + 1)
                 if n not in scope.dead_lines(f) and text[f][n - 1].strip() and not text[f][n - 1].strip().startswith("#")}
        source = "\n".join(text[f][n - 1] for f in found for n in sorted(scope.body_lines(f)))
        rows.append({"app": "vampi", "method": entry["method"], "path": entry["path"], "handler": entry["function"],
                     "language": "Python", "complexity": 1 + sum(map(scope.decisions, found)), "loc": len(lines),
                     "functions": len(found), "requires_auth": yes(any(f.name == "token_validator" for f in found)),
                     "writes_db": yes("session.commit(" in source or "drop_all(" in source)})
    return rows


def java_scope(context, file: str, start: int, end: int) -> tuple[int, int, int]:
    """(decision points, non-blank code lines, functions) of a Java handler and the app methods it calls."""
    source = jslice.F.get(file)
    found = jslice.Slice(context, file, source._ann_start(start), end, lower_types=True, skip_signature=True)
    if found.capped:
        raise SystemExit(f"{file}:{start}: slice was cut off, its complexity would be too low")
    points, lines, count = 0, set(), 0
    for path, ranges in found.meths.items():
        clean = jslice.F.get(path)
        for first, last in ranges:
            text = jslice.blank_annotations("\n".join(clean.cl[first - 1:last]))
            points += len(JAVA_DECISION.findall(text))
            count += "{" in text            # an interface method has no body: not a function that runs
            lines |= {(path, n) for n in clean.locs(first, last)}
    return points, len(lines), count


def java_index(base: Path):
    jslice.F.base = str(base)
    jslice.F.cache.clear()
    return jslice.build_index(str(base), include_enums=True)


def spring_rest_example() -> list[dict]:
    sample = WFD / "samples/spring-rest-example"
    context, rows = java_index(sample / "source"), []
    for entry in json.loads((sample / "facts.json").read_text(encoding="utf-8"))["endpoints"]:
        method, path = entry["id"].split(" ", 1)
        points, loc, count = java_scope(context, entry["handler"]["file"], *entry["handler"]["lines"])
        rows.append({"app": "spring-rest-example", "method": method, "path": path, "handler": entry["handler"]["method"],
                     "language": "Java", "complexity": 1 + points, "loc": loc, "functions": count,
                     "requires_auth": "no",         # the app has no security code
                     "writes_db": yes(entry["writes_state"])})
    return rows


def blogapi() -> list[dict]:
    context, rows = java_index(WFD / "raw_slices/blogapi"), []
    with (WFD / "selection/endpoints.csv").open(encoding="utf-8-sig", newline="") as handle:
        entries = [r for r in csv.DictReader(handle) if r["app"] == "blogapi"]
    for entry in entries:
        file, start, end = re.match(r"controller (\S+?):(\d+)-(\d+)", entry["source_files"]).groups()
        points, loc, count = java_scope(context, file, int(start), int(end))
        rows.append({"app": "blogapi", "method": entry["method"], "path": entry["path"], "handler": entry["handler"],
                     "language": "Java", "complexity": 1 + points, "loc": loc, "functions": count,
                     "requires_auth": entry["requires_auth"], "writes_db": entry["state_changing"]})
    return rows


def build() -> list[dict]:
    rows = vampi() + spring_rest_example() + blogapi()
    return [{**row, "level": level(row["complexity"])} for row in rows]


def main() -> int:
    rows, out = build(), HERE / "complexity.csv"
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for app in dict.fromkeys(r["app"] for r in rows):
        group = [r for r in rows if r["app"] == app]
        levels = Counter(r["level"] for r in group)
        print(f"{app:20} {len(group):2} endpoints  " + "  ".join(f"{l} {levels[l]:2}" for l in ("low", "medium", "high"))
              + f"  complexity {sorted(r['complexity'] for r in group)}")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
