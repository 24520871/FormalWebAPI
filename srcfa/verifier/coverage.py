import itertools

from ..testing.generator import typed
from .reports import CoverageResult, Obligation


def coverage_and_obligations(loaded, analysis, cases):
    declared = {b.id for b in analysis.branches}
    hit = {b for c in cases if c.reference.result.status == "OK" for b in c.reference.source_branches}
    if not hit <= declared:
        raise ValueError("worker reported an unknown source branch")
    ratio = len(hit) / len(declared) if declared else 1.0
    coverage = CoverageResult(status="PASS" if ratio >= loaded.task.validation.mandatory_branch_coverage else "FAIL",
                              source_branches_hit=len(hit), source_branches_total=len(declared), unhit=sorted(declared - hit))
    obligations = []
    def add(identity, kind, predicate, relevant):
        items = [c for c in cases if relevant(c)]
        status = ("VIOLATED" if any(c.confirmed and c.comparison in ("RETURN_MISMATCH", "TYPE_MISMATCH") for c in items) else
                  "UNKNOWN" if any(c.comparison != "MATCH" for c in items) else
                  "SATISFIED_ON_TESTS" if items else "UNTESTED")
        obligations.append(Obligation(id=identity, kind=kind, predicate=predicate, status=status,
                           required=loaded.task.validation.require_all_declared_obligations,
                           evidence=[c.input.case_id for c in items]))
    for branch in analysis.branches:
        add(branch.id, "BRANCH", f"branch at line {branch.line} takes {branch.direction}; behavior agrees on exercised cases",
            lambda c, b=branch: b.id in c.reference.source_branches)
    for index, kind in enumerate(loaded.task.interface.input_types):
        if kind == "Int":
            add(f"signed-{index}", "SIGNED_DOMAIN", f"argument {index} includes negative integers", lambda c, i=index: int(c.input.args[i].value) < 0)
            add(f"large-{index}", "LARGE_INTEGER", f"argument {index} includes integers outside signed 64-bit range", lambda c, i=index: abs(int(c.input.args[i].value)) > 2**63)
    for number, boundary in enumerate(analysis.boundaries):
        for delta in (-1, 0, 1):
            add(f"boundary-{number}-{delta + 1}", "BOUNDARY", f"argument {boundary.argument} = {boundary.value + delta}",
                lambda c, b=boundary, d=delta: c.input.args[b.argument] == typed("Int", b.value + d))
    booleans = [i for i, kind in enumerate(loaded.task.interface.input_types) if kind == "Bool"]
    for number, values in enumerate(itertools.islice(itertools.product((False, True), repeat=len(booleans)), 513)):
        if not booleans:
            break
        add(f"boolean-{number}", "BOOLEAN_COMBINATION", f"Boolean argument combination {values}",
            lambda c, v=values: tuple(c.input.args[i].value for i in booleans) == v)
    return coverage, tuple(obligations)
