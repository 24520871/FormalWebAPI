from __future__ import annotations

from ..schemas import InputCase
from ..serialization import canonical_bytes, digest
from .generator import argument_key


class Corpus:
    def __init__(self, fixed: tuple[InputCase, ...]):
        self.fixed = fixed
        self.adaptive: dict[str, InputCase] = {}
        self.regression: dict[str, InputCase] = {}
        self._ids = {case.case_id: argument_key(case) for case in fixed}

    def add(self, case: InputCase, *, regression: bool) -> bool:
        key = argument_key(case)
        if case.case_id in self._ids and self._ids[case.case_id] != key:
            raise ValueError("corpus case ID collision")
        self._ids[case.case_id] = key
        target = self.regression if regression else self.adaptive
        added = key not in target
        target.setdefault(key, case)
        return added

    def cases(self) -> tuple[InputCase, ...]:
        result, seen = [], set()
        for case in (*self.regression.values(), *self.fixed, *self.adaptive.values()):
            key = argument_key(case)
            if key not in seen:
                result.append(case)
                seen.add(key)
        return tuple(result)

    def identity(self) -> str:
        return digest(canonical_bytes(sorted(argument_key(case) for case in self.cases())))

    def manifest(self) -> dict:
        return {"schema_version": 1, "digest": self.identity(),
                "fixed": [c.model_dump(mode="json") for c in self.fixed],
                "adaptive": [c.model_dump(mode="json") for c in self.adaptive.values()],
                "regression": [c.model_dump(mode="json") for c in self.regression.values()]}
