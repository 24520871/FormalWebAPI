"""Guest-only reference execution. Original bytes compile/execute unchanged."""
import contextlib
import io
import json
from pathlib import Path
import re
import sys


def decode(value, kind):
    if value.get("type") != kind or set(value) != {"type", "value"}:
        raise ValueError("wrong input type")
    data = value["value"]
    if kind == "Int":
        if type(data) is not str or len(data) > 4096 or not re.fullmatch(r"0|-[1-9][0-9]*|[1-9][0-9]*", data):
            raise ValueError("noncanonical integer")
        return int(data)
    if (kind == "Bool" and type(data) is bool) or (kind == "String" and type(data) is str):
        return data
    raise ValueError("unsupported input type")


def main():
    task = json.loads(Path("Task.json").read_text())
    analysis = json.loads(Path("Analysis.json").read_text())
    case = json.loads(Path("Input.json").read_text())
    result = {"schema_version": 1, "case_id": case["case_id"], "status": "DOMAIN_REJECTED"}
    hits = set()
    try:
        kinds = task["interface"]["input_types"]
        if len(case["args"]) != len(kinds):
            raise ValueError("wrong arity")
        args = [decode(v, t) for v, t in zip(case["args"], kinds)]
    except (ValueError, TypeError, KeyError):
        print(json.dumps({"schema_version": 1, "result": result, "source_branches": [], "runtime_version": sys.version.split()[0]}))
        return
    source = Path("source") / analysis["source_file"]
    filename = str(source.resolve())
    edges = {(b["line"], b["successor"]): b["id"] for b in analysis["branches"]}
    previous = {}

    def trace(frame, event, arg):
        if frame.f_code.co_filename == filename and frame.f_code.co_name == task["source"]["entrypoint"]:
            key = id(frame)
            if event in ("line", "return"):
                current = frame.f_lineno if event == "line" else -analysis["function_line"]
                edge = edges.get((previous.get(key), current))
                if edge:
                    hits.add(edge)
                previous[key] = current
            if event == "return":
                previous.pop(key, None)
        return trace

    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            namespace = {"__name__": "srcfa_reference"}
            exec(compile(source.read_bytes(), filename, "exec"), namespace)
            sys.settrace(trace)
            try:
                output = namespace[task["source"]["entrypoint"]](*args)
            finally:
                sys.settrace(None)
        expected = task["interface"]["output_type"]
        actual = {int: "Int", bool: "Bool", str: "String"}.get(type(output))
        if actual != expected:
            result.update(status="UNSUPPORTED", diagnostic="SOURCE_OUTPUT_OUTSIDE_CONTRACT")
        else:
            value = str(output) if actual == "Int" else output
            result.update(status="OK", outcome={"kind": "RETURN", "value": {"type": actual, "value": value}})
    except BaseException as error:
        result.update(status="UNSUPPORTED", diagnostic="SOURCE_EXCEPTION:" + type(error).__name__)
    print(json.dumps({"schema_version": 1, "result": result, "source_branches": sorted(hits), "runtime_version": sys.version.split()[0]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
