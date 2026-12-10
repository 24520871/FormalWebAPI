from concurrent.futures import ThreadPoolExecutor
import unittest

from srcfa.budget import Budget, BudgetExhausted
from srcfa.config import LoopConfig


class BudgetTests(unittest.TestCase):
    def test_restore_keeps_charged_calls_tokens_round_and_original_wall_limit(self):
        config = LoopConfig(max_model_calls=2, wall_timeout_s=100.0)
        restored = Budget.restore(config, [{"call": 1, "repair_round": 0, "input_tokens": 12, "output_tokens": 30}], elapsed_s=25.0)
        snapshot = restored.snapshot()
        self.assertEqual(snapshot["model_calls"], 1)
        self.assertEqual(snapshot["reserved_input_tokens"], 12)
        self.assertEqual(snapshot["reserved_output_tokens"], 30)
        self.assertLessEqual(snapshot["remaining_wall_s"], 75.0)
        restored.reserve(input_tokens=1, output_tokens=1, repair_round=1)
        with self.assertRaises(BudgetExhausted):
            restored.reserve(input_tokens=1, output_tokens=1, repair_round=1)
        with self.assertRaises(ValueError):
            Budget.restore(config, [{"call": 2, "repair_round": 0, "input_tokens": 1, "output_tokens": 1}], elapsed_s=0.0)
        expired = Budget.restore(config, [], elapsed_s=101.0)
        with self.assertRaises(BudgetExhausted):
            expired.reserve(input_tokens=1, output_tokens=1)

    def test_initial_call_and_five_repairs_are_charged_before_invocation(self):
        budget = Budget(LoopConfig())
        for repair_round in range(6):
            ticket = budget.reserve(input_tokens=10, output_tokens=20, repair_round=repair_round)
            self.assertEqual(ticket.call, repair_round + 1)
        with self.assertRaises(BudgetExhausted):
            budget.reserve(input_tokens=10, output_tokens=20, repair_round=6)
        self.assertEqual(budget.snapshot()["model_calls"], 6)

    def test_token_exhaustion_is_atomic_and_failed_or_invalid_calls_are_not_refunded(self):
        budget = Budget(LoopConfig(max_total_input_tokens=10, max_total_output_tokens=20))
        budget.reserve(input_tokens=10, output_tokens=20)
        before = budget.snapshot()
        with self.assertRaises(BudgetExhausted):
            budget.reserve(input_tokens=0, output_tokens=1)
        self.assertEqual(budget.snapshot()["model_calls"], before["model_calls"])
        self.assertEqual(budget.snapshot()["reserved_output_tokens"], 20)

    def test_wall_deadline_and_zero_repair_budget(self):
        now = [0.0]
        budget = Budget(LoopConfig(wall_timeout_s=5.0, max_repair_rounds=0), clock=lambda: now[0])
        with self.assertRaises(BudgetExhausted):
            budget.reserve(input_tokens=1, output_tokens=1, repair_round=1)
        budget.reserve(input_tokens=1, output_tokens=1)
        now[0] = 5.0
        with self.assertRaises(BudgetExhausted):
            budget.reserve(input_tokens=1, output_tokens=1)
        self.assertEqual(budget.snapshot()["remaining_wall_s"], 0)

    def test_parallel_reservations_cannot_exceed_the_call_limit(self):
        budget = Budget(LoopConfig(max_model_calls=3))
        def reserve(_):
            try:
                budget.reserve(input_tokens=1, output_tokens=1)
                return True
            except BudgetExhausted:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, range(30))), 3)
        self.assertEqual(budget.snapshot()["model_calls"], 3)

    def test_invalid_reservations_do_not_consume_budget(self):
        budget = Budget(LoopConfig())
        for values in ((True, 1, 0), (1, 0, 0), (-1, 1, 0), (1, 1, -1)):
            with self.assertRaises(ValueError):
                budget.reserve(input_tokens=values[0], output_tokens=values[1], repair_round=values[2])
        self.assertEqual(budget.calls, 0)
