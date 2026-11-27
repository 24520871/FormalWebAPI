"""Extract provider failures from SDK notifications for execution summaries."""


def runtime_failure(payload: dict) -> dict[str, str]:
    event = payload.get("event", {})
    if event.get("type") != "turn/end":
        return {}
    reason = event.get("data", {}).get("reason", {})
    error = reason.get("error", {})
    if reason.get("kind") != "error" or not error.get("message"):
        return {}
    result = {"error": str(error["message"])}
    if error.get("code"):
        result["error_code"] = str(error["code"])
    return result
