from __future__ import annotations

import itertools
import random

from ..analyzer.python_ast import SourceAnalysis
from ..schemas import InputCase, TypedValue
from ..serialization import canonical_bytes, digest
from ..tasks import LoadedTask


def argument_key(case: InputCase) -> str:
    return digest(canonical_bytes([v.model_dump(mode="json") for v in case.args]))


def make_case(values: tuple[TypedValue, ...] | list[TypedValue]) -> InputCase:
    identity = digest(canonical_bytes([v.model_dump(mode="json") for v in values]))[7:31]
    return InputCase(schema_version=1, case_id="case-" + identity, args=values)


def typed(kind, value):
    return TypedValue(type=kind, value=str(value) if kind == "Int" else value)


def defaults(loaded: LoadedTask) -> list[TypedValue]:
    return [typed(kind, {"Int": 0, "Bool": False, "String": ""}[kind]) for kind in loaded.task.interface.input_types]


def random_cases(loaded: LoadedTask, seed: int, count: int, excluded: set[str]) -> tuple[InputCase, ...]:
    rng, cases, seen = random.Random(seed), [], set(excluded)
    for _ in range(max(64, count * 32)):
        args = []
        for kind in loaded.task.interface.input_types:
            if kind == "Int":
                value = rng.choice([rng.randint(-16, 16), rng.randint(-(10**80), 10**80)])
            elif kind == "Bool":
                value = bool(rng.getrandbits(1))
            else:
                value = rng.choice(["", "a", "é", "e\u0301", "Tiếng Việt", "汉字", "😀", "\n", str(rng.randrange(100000))])
            args.append(typed(kind, value))
        case = make_case(args)
        key = argument_key(case)
        if key not in seen and len(canonical_bytes(case)) <= loaded.task.validation.max_input_bytes:
            seen.add(key)
            cases.append(case)
        if len(cases) >= count:
            break
    return tuple(cases) if count else ()


def generate_initial(loaded: LoadedTask, analysis: SourceAnalysis, seed: int, limit: int) -> tuple[InputCase, ...]:
    cases, seen = [], set()
    def add(case):
        key = argument_key(case)
        if key not in seen and len(cases) < limit:
            seen.add(key)
            cases.append(case)
    if len(loaded.fixtures) > limit:
        raise ValueError("fixed development budget cannot drop mandatory fixtures")
    for case in loaded.fixtures:
        add(case)
    base = defaults(loaded)
    booleans = [i for i, kind in enumerate(loaded.task.interface.input_types) if kind == "Bool"]
    for combination in itertools.islice(itertools.product((False, True), repeat=len(booleans)), limit):
        args = list(base)
        for index, value in zip(booleans, combination):
            args[index] = typed("Bool", value)
        add(make_case(args))
    for boundary in analysis.boundaries:
        for number in (boundary.value - 1, boundary.value, boundary.value + 1):
            args = list(base)
            args[boundary.argument] = typed("Int", number)
            add(make_case(args))
    for index, kind in enumerate(loaded.task.interface.input_types):
        values = {"Int": (-1, 0, 1, 10**80, -(10**80)), "Bool": (False, True),
                  "String": ("", "a", "Tiếng Việt", "é", "e\u0301")}[kind]
        for value in values:
            args = list(base)
            args[index] = typed(kind, value)
            add(make_case(args))
    for case in random_cases(loaded, seed, limit - len(cases), seen):
        add(case)
    return tuple(cases)
