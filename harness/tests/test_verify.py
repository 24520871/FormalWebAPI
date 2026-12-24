import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import verify

SOURCE = "{'status': 'fail', 'message': 'x', 'data': 1}"


def response(status, body=None):
    return {"status": status, **({} if body is None else {"body": ["json", body]})}


class DescribeTest(unittest.TestCase):
    def test_no_value_reaches_the_feedback(self):
        secret = "SECRET-INPUT"
        differences = [
            {"response": {"python": response(200, {"message": secret, secret: 1}), "lean": response(200, {"message": "y"})}},
            {"response": {"python": response(404, {"message": secret}), "lean": {"status": "external", "body": ["text", secret]}}},
            {"response": {"python": response(500), "lean": response(200, {"data": secret})},
             "users": {"python": [{"username": secret}], "lean": []}},
            "no output from Lean",
        ]
        entry = {"passed": 1, "failed": [{"case": f"fuzz:{secret}", "difference": d} for d in differences]}
        text = verify.feedback(entry, SOURCE, unchanged=False)
        self.assertNotIn(secret, text)
        self.assertNotIn("fuzz:", text)
        for expected in ("4 of 5", "message", "<field> (missing in Lean)", "status 500, Lean returns 200", "users", ".external"):
            self.assertIn(expected, text)


class ContentTypeTest(unittest.TestCase):
    """The header is compared by the verifier and named, without its value, in the feedback."""

    def difference(self, status, lean_type, text='{"data": 1}', lean_body=None):
        with patch.object(sys, "path", [str(verify.DIFFERENTIAL), *sys.path]):
            import run
        python = {"status": status, "content_type": "application/json", "text": text, "state": {}}
        lean = {"response": {"status": status, "content_type": lean_type, "json": lean_body or {"data": 1}}, "state": {}}
        found = run.difference(run.normalise_reference({"function": "f"}, python), run.normalise_candidate(lean))
        return found, run.pattern(found)

    def test_equal_header_passes(self):
        self.assertEqual(self.difference(200, "application/json")[0], {})

    def test_other_or_missing_header_fails(self):
        for lean_type in ("text/SECRET", None):
            found, label = self.difference(200, lean_type)
            self.assertEqual(label, "same status, other Content-Type")
            text = verify.describe(found, SOURCE)
            self.assertIn("Content-Type headers differ", text)
            self.assertNotIn("bodies differ", text)
            self.assertNotIn("SECRET", text)
            self.assertNotIn("application/json", text)

    def test_header_and_body_are_both_reported(self):
        found, label = self.difference(200, None, lean_body={"data": 2})
        self.assertEqual(label, "same status, other Content-Type and body")
        text = verify.describe(found, SOURCE)
        self.assertIn("Content-Type headers differ", text)
        self.assertIn("differing fields: data", text)

    def test_framework_500_header_is_not_compared(self):
        self.assertEqual(self.difference(500, None)[0], {})


class LoopTest(unittest.TestCase):
    def run_loop(self, failures, rounds):
        """Fake model and verifier: round n compiles and fails failures[n] cases (None: does not compile)."""
        contexts, numbers = [], iter(range(99))

        def translate(client, task, out, repairs, timeout, context):
            number = next(numbers)
            contexts.append(context)
            out.mkdir(parents=True)
            (out / "Impl.lean").write_text(verify.HEADER + f"-- v{number}\n" + verify.FOOTER, encoding="utf-8")
            return {"ok": failures[number] is not None, "rounds": 1, "prompt_tokens": 1, "completion_tokens": 1}

        def check(endpoint, round_dir, inputs):
            count = failures[int(round_dir.name.split("_")[1])]
            bad = {"case": "c", "difference": {"response": {"python": response(500), "lean": response(200)}}}
            return {"passed": 5 - count, "failed": [bad] * count}

        client = type("Client", (), {"model": "fake"})()
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, "translate", translate):
            result = verify.verify_endpoint(client, {"endpoint": "home"}, Path(tmp), rounds, 1, 1, [], SOURCE, check)
            final = Path(tmp, "final/home/Impl.lean")
            return result, contexts, final.read_text(encoding="utf-8") if final.exists() else None

    def test_stops_when_everything_passes(self):
        result, contexts, final = self.run_loop([3, 0, 0], 10)
        self.assertTrue(result["verified"])
        self.assertEqual(len(contexts), 2)
        self.assertIsNone(contexts[0])
        self.assertIn("-- v0", contexts[1][0]["content"])
        self.assertIn("-- v1", final)

    def test_keeps_best_round_at_the_limit(self):
        result, contexts, final = self.run_loop([3, 1, None, 2], 4)
        self.assertFalse(result["verified"])
        self.assertEqual((result["best_round"], result["best_failed"]), (1, 1))
        self.assertIn("-- v1", final)
        self.assertEqual(contexts[2], contexts[3])   # a round that does not compile adds nothing


if __name__ == "__main__":
    unittest.main()
