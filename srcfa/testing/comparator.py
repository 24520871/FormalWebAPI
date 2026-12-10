from ..schemas import ExecutionResult, Record


class Comparison(Record):
    code: str
    pointer: str | None = None


def compare(expected: ExecutionResult, actual: ExecutionResult | None) -> Comparison:
    if expected.status != "OK":
        return Comparison(code="SOURCE_UNRESOLVED")
    if actual is None:
        return Comparison(code="TARGET_UNRESOLVED")
    if actual.case_id != expected.case_id:
        return Comparison(code="PROTOCOL_ERROR")
    if actual.status != "OK":
        return Comparison(code={"TIMEOUT": "TARGET_TIMEOUT", "CRASH": "TARGET_CRASH", "RESOURCE_LIMIT": "TARGET_RESOURCE_LIMIT",
                                "PROTOCOL_ERROR": "PROTOCOL_ERROR", "INFRA_ERROR": "INFRA_ERROR"}.get(actual.status, "TARGET_UNRESOLVED"))
    if expected.outcome.value.type != actual.outcome.value.type:
        return Comparison(code="TYPE_MISMATCH", pointer="/outcome/value/type")
    if expected.outcome != actual.outcome:
        return Comparison(code="RETURN_MISMATCH", pointer="/outcome/value/value")
    return Comparison(code="MATCH")
