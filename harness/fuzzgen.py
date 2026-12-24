"""Let the model write the test-input generator of each VAmPI endpoint: prompt -> Hypothesis strategy -> run it
-> send the cases to the real app -> tell the model what is still not exercised -> at most --calls answers.
It stops early only when every line and branch is taken, except those excused in differential/excused.json.
Every correction starts from the best generator so far; an empty or worse answer does not replace it.

Independence from the translation. The model has no tools: it sees only the messages sent here. They are built
from PROMPT_FILES (the app's own source, its OpenAPI slice, its schema) and from what the real app did. Before
every request `guard` refuses a message written by this script that holds any sign of the Lean side, and every
request is kept word for word in attempts/<n>/messages.json. No Lean is run here.

Usage (repo root; Windows: set PYTHONUTF8=1):
  python -m harness.fuzzgen --config harness/config.qwen.yaml [--only auth_login,user_delete] [--calls 5]
Output: results/raw_outputs/vampi_fuzzgen/<time>/<endpoint>/
  attempts/<n>/{messages.json,reply.txt,strategy.py,cases.jsonl,report.json}, strategy.py and cases.jsonl (best), log.json
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import load_settings
from .llm_client import ChatClient, EmptyContentError
from .tasks import ROOT
from .translate import ask

BASE = ROOT / "benchmarks/vampi"
APP = BASE / "data/raw/vampi/VAmPI"
PROCESSED = BASE / "data/processed/vampi"
DIFFERENTIAL = BASE / "verification/differential"
PYTHON = BASE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MODELS = ["models/user_model.py", "models/books_model.py", "config.py", "app.py"]
# Anything that belongs to the Lean side or to earlier results. Checked on every message this script writes.
FORBIDDEN = re.compile(r"\blean4?\b|\.lean\b|vampiformal|formal_ground_truth|raw_outputs|translat|theorem|"
                       r"\bhandle[A-Z]\w+|ApiResponse|harness", re.I)
RETRY_WAIT = 30         # seconds before calling again after a broken connection
ENOUGH, RARE, WASTE = 60, 5, 0.10       # inputs reaching the view; inputs per outcome; share stopped by connexion

SYSTEM = """You write a test-input generator for one endpoint of a Flask API, with the Python library Hypothesis. The inputs will be sent to the real app; aim at everything the endpoint can do: each response, each uncaught exception, each effect on the database.
Write one Python block that defines `case`:
```python
@st.composite
def case(draw):
    ...
    return {"fixture": ..., "params": ..., "auth": ..., "body": ...}
```
What `case` returns (each input brings its own whole database):
- "fixture": {"users": [...], "books": [...]}, the rows before the request, at most 8 per table. A user row has exactly id, username, password, email (strings) and admin (bool); a book row has exactly id, book_title, secret_content and user_id (an integer or None). Ids are integers from 1. users.id, users.username, books.id and books.book_title are unique. Foreign keys are not enforced.
- "params": one string per {parameter} in the path; {} if there is none.
- "auth": None (no Authorization header), {"raw": "<header text>"} (printable ASCII and tabs), or jwt_auth(sub="name", key="random", alg="HS256", iat=-10, exp=3600, nbf=None, error=None, scheme="Bearer"). iat, exp and nbf are offsets in seconds from now, at least 10 away from 0, or None to leave the claim out; sub=None leaves out the subject; error adds a claim named "error".
- "body": any JSON value without floats, for POST and PUT only; leave the key out to send no body.
- "choices": only for GET /createdb: three integers from 0 to 99, the app's random draws in order.
Rules:
- Drawing every field independently almost never makes several conditions hold together. Draw a scenario first, and build it on purpose, taking names, passwords and titles from the rows of the fixture. Cover the complete success path, then break one condition at a time, and keep a share of fully random inputs.
- The framework (connexion) checks the request against the OpenAPI document and the Authorization header before the handler runs. Inputs stopped there are wasted: keep them under 10%.
- st.sampled_from takes plain values, st.one_of takes strategies; only draw(strategy) gives a value.
- `st` (hypothesis.strategies) and `jwt_auth` are already defined. Only hypothesis, string, json and math may be imported. All randomness comes from `draw`. No files, no network, no eval, no names with double underscores.
- The app runs with vulnerable=1 and tokentimetolive=60.
Answer with the code in one ```python block."""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_routes() -> dict[str, dict]:
    entries = json.loads(read(PROCESSED / "manifest.json"))["endpoints"]
    return {e["endpoint"]: {"endpoint": e["endpoint"], "method": e["method"], "path": e["path"], "function": e["function"],
                            "view": e["source"].split("VAmPI/", 1)[1]} for e in entries}


def load_scope():
    """differential/scope.py: the app functions a view can call (standard library only)."""
    spec = importlib.util.spec_from_file_location("vampi_scope", DIFFERENTIAL / "scope.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCOPE = load_scope()


def slice_source(name: str, used: set[tuple[str, str]], text: str = "") -> str:
    """An app file without the functions this endpoint cannot call (and without the JSON schemas not named in
    `text`). What is kept is word for word; model constructors and columns always stay."""
    source = read(APP / name)
    lines, drop = source.split("\n"), set()

    def remove(node) -> None:
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        drop.update(range(first, node.end_lineno + 1))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")     # an invalid escape in a regex of the app
        tree = ast.parse(source)
    for item in tree.body:
        if isinstance(item, ast.FunctionDef) and (name, item.name) not in used:
            remove(item)
        elif isinstance(item, ast.ClassDef):
            for method in item.body:
                if isinstance(method, ast.FunctionDef) and method.name != "__init__" and (name, f"{item.name}.{method.name}") not in used:
                    remove(method)
        elif name.endswith("json_schemas.py") and isinstance(item, ast.Assign) and item.targets[0].id not in text:
            remove(item)
    kept = "\n".join(line for number, line in enumerate(lines, 1) if number not in drop)
    return re.sub(r"\n{3,}", "\n\n", kept).strip()


def app_source(route: dict) -> dict[str, str]:
    """{file: the part of it this endpoint uses}."""
    used = {(f.file, f.name) for f in SCOPE.scope(route["view"], route["function"])}
    out = {}
    for path in prompt_files(route)[:-2]:
        name = path.relative_to(APP).as_posix()
        if name.startswith("api_views/") and not name.endswith("json_schemas.py") and not any(file == name for file, _ in used):
            continue
        out[name] = slice_source(name, used, "\n".join(out.values())) if name.startswith(("api_views/", "models/")) else read(path).strip()
    return {name: text for name, text in out.items() if text}


def prompt_files(route: dict) -> list[Path]:
    """The only files whose content reaches the model."""
    views = dict.fromkeys([route["view"], "api_views/users.py", "api_views/json_schemas.py"])
    return [APP / name for name in [*views, *MODELS]] + [
        PROCESSED / "endpoints" / route["endpoint"] / "spec.yaml", PROCESSED / "schema/schema.json"]


def build_prompt(route: dict) -> str:
    *_, spec, schema = prompt_files(route)
    columns = {e["table"]: {name: {k: v for k, v in f.items() if k in ("sqlalchemy_type", "nullable", "unique")}
                            for name, f in e["fields"].items()} for e in json.loads(read(schema))["entities"].values()}
    return "\n\n".join([
        f"# Endpoint: {route['method']} {route['path']}, handled by `{route['function']}` in {route['view']}",
        "Source of the app. Functions this endpoint never calls are left out.",
        *(f"### {name}\n```python\n{text}\n```" for name, text in app_source(route).items()),
        f"### OpenAPI\n```yaml\n{read(spec)}\n```",
        f"### Database columns\n```json\n{json.dumps(columns)}\n```"])


def guard(messages: list[dict]) -> None:
    """Refuse to send anything of the Lean side. The model's own earlier answers are not checked."""
    for message in messages:
        if message["role"] != "assistant" and (found := FORBIDDEN.search(message["content"])):
            raise SystemExit(f"leak guard: {found.group(0)!r} in a {message['role']} message; nothing was sent")


def clean_env() -> dict:
    keep = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "LANG")}
    return {**keep, "PYTHONUTF8": "1", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def run_strategy(attempt: Path, route: dict, seed: int, count: int, timeout: float = 180) -> dict:
    """Run the strategy in a temporary directory outside the repository; writes attempt/cases.jsonl."""
    with tempfile.TemporaryDirectory(prefix="fuzzgen-") as tmp:
        for source in (DIFFERENTIAL / "generate.py", DIFFERENTIAL / "inputs.py", attempt / "strategy.py"):
            shutil.copy(source, tmp)
        Path(tmp, "route.json").write_text(json.dumps(route), encoding="utf-8")
        try:
            done = subprocess.run([str(PYTHON), "-s", "generate.py", "strategy.py", "--route", "route.json", "--out",
                                   "cases.jsonl", "--seed", str(seed), "--count", str(count)], cwd=tmp, env=clean_env(),
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"error": f"the generator did not finish within {timeout:.0f} seconds"}
        try:
            result = json.loads(done.stdout.strip().split("\n")[-1])
        except ValueError:
            return {"error": "the generator stopped without a result", "internal": done.stderr[-2000:]}
        if "error" not in result:
            shutil.copy(Path(tmp, "cases.jsonl"), attempt / "cases.jsonl")
        return result


def run_app(attempt: Path, route: dict) -> dict:
    """Send the cases to the real app; coverage and outcomes of this endpoint."""
    with tempfile.TemporaryDirectory(prefix="fuzzgen-") as tmp:
        report = Path(tmp, "coverage.json")
        done = subprocess.run([str(PYTHON), str(DIFFERENTIAL / "coverage_check.py"), str(attempt / "cases.jsonl"),
                               "--json", str(report)], cwd=ROOT, env=clean_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600)
        if not report.is_file():
            raise RuntimeError(f"coverage_check.py failed on {route['endpoint']}: {done.stderr[-2000:]}")
        return json.loads(read(report))[route["endpoint"]]


def quote(place: str, route: dict) -> str:
    """'User.get_user:75' or 'delete_user:212->213' with the source text, so no line numbers have to be counted."""
    function, where = place.rsplit(":", 1)
    file = route["view"]
    if "." in function:
        file = "models/user_model.py" if function.startswith("User.") else "models/books_model.py"
    elif f"def {function}(" not in read(APP / file):
        file = "api_views/users.py"
    lines = read(APP / file).split("\n")
    text = lambda number: f"`{lines[int(number) - 1].strip()}`"
    if "->" not in where:
        return f"{function}: {text(where)}"
    start, end = where.split("->")
    return f"{function}: from {text(start)} to " + ("the end of the function" if end == "exit" else text(end))


def problems(run: dict, app: dict | None, route: dict) -> list[str]:
    """What is still wrong with a generator; empty when it is good enough."""
    if "error" in run:
        return [f"The generator failed:\n{run['error']}"]
    out = []
    if run["kept"] < run["drawn"] * 0.8:
        out.append(f"Only {run['kept']} of {run['drawn']} drawn cases are usable. Dropped:\n"
                   + "\n".join(f"- {n} x {reason}" for reason, n in run["dropped"].items()))
    if app is None:
        return out or ["The generator produced no usable case."]
    if app["reached"] < app["inputs"] * (1 - WASTE):
        out.append(f"{app['inputs'] - app['reached']} of {app['inputs']} inputs were stopped by the framework before the handler.")
    if app["reached"] < ENOUGH:
        out.append(f"Only {app['reached']} different inputs reached the handler; at least {ENOUGH} are needed.")
    if app["missing_lines"]:
        out.append("Lines never run:\n" + "\n".join(f"- {quote(p, route)}" for p in app["missing_lines"]))
    if app["missing_branches"]:
        out.append("Branches never taken:\n" + "\n".join(f"- {quote(p, route)}" for p in app["missing_branches"]))
    view = read(APP / route["view"]).split("\n")
    rare = {k: n for k, n in app["outcomes"].items() if n < RARE}
    if rare:
        out.append(f"Outcomes reached by fewer than {RARE} inputs:\n" + "\n".join(
            f"- {n} x " + (k if k == "HTTP 500" else f"`{view[int(k.split()[-1]) - 1].strip()}`") for k, n in rare.items()))
    return out


def score(run: dict, app: dict | None) -> tuple:
    """Smaller is better: first what is never exercised, then rare outcomes, then waste."""
    if "error" in run or app is None:
        return (1, 0, 0, 0)
    return (0, len(app["missing_lines"]) + len(app["missing_branches"]),
            sum(n < RARE for n in app["outcomes"].values()), app["inputs"] - app["reached"])


def feedback(found: list[str]) -> str:
    return ("I ran your generator and sent its inputs to the real app.\n\n" + "\n\n".join(found)
            + "\n\nImprove the generator and keep what already works. If this endpoint cannot reach one of these places, "
              "say why in a one-line comment in the code. Return the full code in one ```python block.")


def generate(client, route: dict, out: Path, calls: int, seed: int, count: int, run=run_strategy, app=run_app) -> dict:
    """At most `calls` answers. Every request holds the task and, once there is an answer that ran, the best one so
    far with its feedback; `note` says what happened to the answer after it."""
    base = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(route)}]
    rounds, best, note = [], None, ""       # best: {"call", "score", "reply", "feedback"}
    for number in range(calls):
        messages = [*base, {"role": "assistant", "content": best["reply"]}, {"role": "user", "content": best["feedback"]}] \
            if best else [dict(m) for m in base]
        messages[-1] = {"role": "user", "content": messages[-1]["content"] + note}
        attempt, row = out / "attempts" / str(number), {"call": number, "corrects_call": best and best["call"]}
        attempt.mkdir(parents=True)
        guard(messages)
        (attempt / "messages.json").write_text(json.dumps(messages, indent=1, ensure_ascii=False), encoding="utf-8")
        rounds.append(row)
        started = time.monotonic()
        try:
            reply = ask(client, messages)
        except RuntimeError as error:
            empty = isinstance(error, EmptyContentError)
            row.update(error=str(error)[:500], seconds=round(time.monotonic() - started), meta=client.last_meta if empty else None)
            if empty:
                note = "\n\nYour last answer was empty: the reasoning used all the space. Think briefly, then write the code."
            elif re.match(r"HTTP 4", str(error)):       # wrong key, wrong model: calling again cannot help
                break
            else:
                time.sleep(RETRY_WAIT)
            continue
        row.update(seconds=round(time.monotonic() - started), meta=client.last_meta)
        (attempt / "reply.txt").write_text(reply, encoding="utf-8")
        blocks = re.findall(r"```python\n(.*?)```", reply, re.S)
        if not blocks:
            note = "\n\nThere was no complete ```python block in your last answer."
            continue
        (attempt / "strategy.py").write_text(blocks[-1], encoding="utf-8")
        result = run(attempt, route, seed, count)
        coverage = app(attempt, route) if result.get("kept") else None
        found = problems(result, coverage, route)
        (attempt / "report.json").write_text(json.dumps({"generator": result, "app": coverage}, indent=1), encoding="utf-8")
        row.update(generator=result, inputs=coverage and coverage["inputs"], reached=coverage and coverage["reached"],
                   never_taken=coverage and coverage["missing_lines"] + coverage["missing_branches"],
                   excused=coverage and coverage.get("excused"), outcomes=coverage and coverage["outcomes"], good=not found)
        new = score(result, coverage)
        # among answers that do not run at all, go on from the latest one
        if best is None or new < best["score"] or best["score"][0] == 1:
            best, note = {"call": number, "score": new, "reply": reply, "feedback": feedback(found)}, ""
            shutil.copyfile(attempt / "strategy.py", out / "strategy.py")
            if coverage:
                shutil.copyfile(attempt / "cases.jsonl", out / "cases.jsonl")
        else:
            note = ("\n\nYou already tried to improve this version once more, but the result was not better and was "
                    "discarded. It had these problems:\n\n" + "\n\n".join(found))
        if not found:
            break
    usage = [(r.get("meta") or {}).get("usage") or {} for r in rounds]
    chosen = rounds[best["call"]] if best else {}
    log = {"endpoint": route["endpoint"], "model": client.model, "temperature": client.temperature,
           "max_tokens": client.max_tokens, "reasoning_effort": getattr(client, "reasoning_effort", None), "seed": seed, "count": count, "calls": len(rounds),
           "error": rounds[-1].get("error"), "best_call": best and best["call"], "good": chosen.get("good", False), "reached": chosen.get("reached"),
           "never_taken": chosen.get("never_taken"), "excused": chosen.get("excused"), "outcomes": chosen.get("outcomes"),
           "prompt_tokens": sum(u.get("prompt_tokens", 0) for u in usage),
           "completion_tokens": sum(u.get("completion_tokens", 0) for u in usage),
           "prompt_files": [p.relative_to(ROOT).as_posix() for p in prompt_files(route)]}
    (out / "log.json").write_text(json.dumps({**log, "rounds": rounds}, indent=1, ensure_ascii=False), encoding="utf-8")
    return log


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=Path("harness/config.qwen.yaml"))
    parser.add_argument("--only", help="comma-separated endpoints")
    parser.add_argument("--calls", type=int, default=5, help="max model calls per endpoint")
    parser.add_argument("--count", type=int, default=150, help="cases drawn per endpoint")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--reasoning-effort", choices=("none", "minimal", "low", "medium", "high"),
                        help="default: the config's value, or the server's own when that is not set")
    parser.add_argument("--jobs", type=int, default=1, help="endpoints at the same time (the server is slow: 1 is safest)")
    parser.add_argument("--out", type=Path, default=ROOT / "results/raw_outputs/vampi_fuzzgen" / time.strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    routes = load_routes()
    wanted = args.only.split(",") if args.only else list(routes)
    if unknown := [e for e in wanted if e not in routes]:
        raise SystemExit(f"unknown endpoint(s): {unknown}; available: {sorted(routes)}")
    settings = load_settings(args.config)
    key = os.environ.get(settings.endpoint.api_key_env)
    if not key:
        raise SystemExit(f"{settings.endpoint.api_key_env} is not set")
    args.out.mkdir(parents=True)

    def one(endpoint: str) -> dict:
        client = ChatClient(settings.endpoint.base_url, settings.endpoint.model, key, temperature=0.2,
                            max_tokens=settings.budget.max_output_tokens, timeout=settings.budget.wall_seconds, stream=True,
                            reasoning_effort=args.reasoning_effort or settings.endpoint.reasoning_effort)
        log = generate(client, routes[endpoint], args.out / endpoint, args.calls, args.seed, args.count)
        print(f"{endpoint:22} calls {log['calls']}, reached {log['reached']}, never taken {log['never_taken']}", flush=True)
        if log["error"]:
            print(f"{'':22} stopped: {log['error']}", flush=True)
        return log

    with ThreadPoolExecutor(args.jobs) as pool:
        logs = list(pool.map(one, wanted))
    print(f"{sum(l['good'] for l in logs)}/{len(logs)} generators meet every rule; output: {args.out}")
    return 0 if all(l["best_call"] is not None for l in logs) else 1


if __name__ == "__main__":
    sys.exit(main())
