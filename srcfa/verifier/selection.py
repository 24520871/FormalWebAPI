"""Lexicographic selection on one common corpus, with an absolute regression gate."""
from ..testing.generator import argument_key


def compiled(report):
    return all(c.status == "PASS" for c in (report.syntax, report.interface, report.audit))


def matching(report):
    return {argument_key(c.input) for c in report.cases if c.comparison == "MATCH" and c.confirmed}


def select_non_regressing(incumbent, challenger, reports, bodies):
    new = reports[challenger]
    if not compiled(new):
        return incumbent, "POLICY_OR_BUILD_REJECTED"
    if incumbent is None:
        return challenger, "FIRST_COMPILABLE"
    old = reports[incumbent]
    if old.corpus_digest != new.corpus_digest:
        raise ValueError("ranking requires the same common corpus")
    if not matching(old) <= matching(new):
        return incumbent, "REGRESSION_REJECTED"
    def rank(report, body):
        return (report.semantic.matched,
                sum(o.status == "SATISFIED_ON_TESTS" for o in report.obligations if o.required),
                -report.semantic.unresolved, -len(body.encode("utf-8")))
    return ((challenger, "IMPROVED") if rank(new, bodies[challenger]) > rank(old, bodies[incumbent])
            else (incumbent, "NO_IMPROVEMENT"))
