import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import repeat, translate

TASK = {"endpoint": "home", "expected_output": {"declarations": ["VampiFormal.V1.h"], "signature": "Unit"}}


class RepeatTest(unittest.TestCase):
    def run_repeat(self, outcomes):
        """Fake model, Lean and verifier. outcomes[n]: cases passed out of 5, "bad" (does not compile), "sorry",
        "no answer" (gateway error) or "unscored" (the verifier fails)."""
        sent, checked = [], []

        class Client:
            model, temperature, max_tokens, last_meta = "fake", 0.2, 10, {"usage": {"prompt_tokens": 2}}

            def complete(self, messages, json_mode):
                sent.append(messages)
                outcome = outcomes[len(sent) - 1]
                if outcome == "no answer":
                    raise RuntimeError("HTTP 400: bad request")
                code = "def h := sorry" if outcome == "sorry" else "def h := 1"
                return f"```lean\n-- v{len(sent) - 1} {outcome}\n{code}\n```"

        def lean_check(path, timeout):
            return "bad" not in path.read_text(encoding="utf-8"), "SECRET-ERROR"

        def check(endpoint, sample_dir, inputs):
            number = int(sample_dir.name.split("_")[1])
            checked.append(number)
            if outcomes[number] == "unscored":
                raise RuntimeError("verifier failed")
            return {"passed": outcomes[number], "failed": ["SECRET-CASE"] * (5 - outcomes[number])}

        with tempfile.TemporaryDirectory() as tmp, patch.object(translate, "build_prompt", lambda task: "TASK"), \
                patch.object(translate, "lean_check", lean_check):
            result = repeat.repeat_endpoint(Client(), TASK, Path(tmp), len(outcomes), 1, [], check)
            final = Path(tmp, "final/home/Impl.lean")
            return result, sent, checked, final.read_text(encoding="utf-8") if final.exists() else None

    def test_every_call_gets_the_same_request_without_feedback(self):
        result, sent, _, _ = self.run_repeat(["bad", 2, "sorry", 5, 1])
        self.assertEqual(len(sent), 5)          # no early stop after a perfect translation, no repair call
        self.assertTrue(all(messages == sent[0] for messages in sent))
        self.assertEqual([m["role"] for m in sent[0]], ["system", "user"])
        self.assertEqual(sent[0][1]["content"], "TASK")
        self.assertEqual(result["prompt_tokens"], 10)

    def test_most_dev_cases_wins(self):
        result, _, _, final = self.run_repeat([2, 4, 3])
        self.assertEqual((result["selected"], result["passed"], result["failed"]), (1, 4, 1))
        self.assertIn("-- v1", final)

    def test_tie_goes_to_the_earliest(self):
        result, _, _, final = self.run_repeat([2, 4, 4])
        self.assertEqual(result["selected"], 1)
        self.assertIn("-- v1", final)

    def test_rejected_translations_are_not_scored(self):
        result, _, checked, _ = self.run_repeat(["bad", "sorry", 0])
        self.assertEqual((result["selected"], result["accepted"], checked), (2, 1, [2]))

    def test_nothing_is_selected_when_none_is_accepted(self):
        result, _, _, final = self.run_repeat(["bad", "sorry"])
        self.assertEqual((result["selected"], result["errors"]), (None, 0))
        self.assertIsNone(final)

    def test_infrastructure_errors_are_reported(self):
        result, _, _, _ = self.run_repeat(["no answer", "unscored", 0])
        self.assertEqual((result["selected"], result["errors"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
