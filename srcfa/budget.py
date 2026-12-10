"""Reserve calls/tokens before provider invocation, including invalid responses."""
from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Lock
from typing import Callable

from .config import LoopConfig


class BudgetExhausted(RuntimeError):
    pass


@dataclass(frozen=True)
class Reservation:
    call: int
    repair_round: int
    input_tokens: int
    output_tokens: int


class Budget:
    def __init__(self, config: LoopConfig, *, clock: Callable[[], float] = time.monotonic):
        self.config, self.clock = config, clock
        self.deadline = clock() + config.wall_timeout_s
        self.calls = self.input_tokens = self.output_tokens = self.repair_round = 0
        self._lock = Lock()

    @classmethod
    def restore(cls, config: LoopConfig, reservations: list[dict], *, elapsed_s: float):
        if elapsed_s < 0:
            raise ValueError("clock moved backwards since the recorded start")
        instance = cls(config)
        for index, item in enumerate(reservations, 1):
            if item["call"] != index:
                raise ValueError("non-contiguous model reservation ledger")
            instance.reserve(input_tokens=item["input_tokens"], output_tokens=item["output_tokens"], repair_round=item["repair_round"])
        instance.deadline -= elapsed_s
        return instance

    def reserve(self, *, input_tokens: int, output_tokens: int, repair_round: int = 0) -> Reservation:
        with self._lock:
            for value in (input_tokens, output_tokens, repair_round):
                if type(value) is not int or value < 0:
                    raise ValueError("budget reservations require nonnegative exact integers")
            if output_tokens == 0:
                raise ValueError("reserve a positive output cap")
            if repair_round < self.repair_round:
                raise ValueError("repair round cannot move backwards")
            limits = self.config
            if (self.clock() >= self.deadline or self.calls >= limits.max_model_calls
                    or repair_round > limits.max_repair_rounds
                    or self.input_tokens + input_tokens > limits.max_total_input_tokens
                    or self.output_tokens + output_tokens > limits.max_total_output_tokens):
                raise BudgetExhausted("model call, round, token or wall budget exhausted")
            self.calls += 1
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens
            self.repair_round = repair_round
            return Reservation(self.calls, repair_round, input_tokens, output_tokens)

    def snapshot(self) -> dict:
        with self._lock:
            return {"schema_version": 1, "model_calls": self.calls, "repair_rounds": self.repair_round,
                    "reserved_input_tokens": self.input_tokens, "reserved_output_tokens": self.output_tokens,
                    "remaining_wall_s": max(0.0, self.deadline - self.clock())}
