"""Deterministic, domain-preserving proposals; caller must replay both runtimes."""
from ..schemas import InputCase
from .generator import argument_key, make_case, typed


def proposals(case: InputCase):
    original = argument_key(case)
    seen = {original}
    for index, arg in enumerate(case.args):
        if arg.type == "Int":
            number = int(arg.value)
            values = (0, 1 if number > 0 else -1, abs(number) // 2 * (1 if number >= 0 else -1))
            values = [n for n in values if (abs(n), n) < (abs(number), number)]
        elif arg.type == "Bool":
            values = (False,) if arg.value else ()
        elif arg.type == "String":
            values = ("", arg.value[:len(arg.value) // 2]) if arg.value else ()
        else:
            values = ()
        for value in values:
            args = list(case.args)
            args[index] = typed(arg.type, value)
            result = make_case(args)
            key = argument_key(result)
            if key not in seen:
                seen.add(key)
                yield result
