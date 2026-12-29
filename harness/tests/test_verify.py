import json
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
    def run_loop(self, failures, rounds, repairs=1, max_calls=None):
        """Fake model and verifier: round n compiles and fails failures[n] cases (None: does not compile)."""
        contexts, numbers = [], iter(range(99))
        allowed = self.allowed = []     # the repairs each round was given

        def translate(client, task, out, repairs, timeout, context):
            number = next(numbers)
            contexts.append(context)
            allowed.append(repairs)
            out.mkdir(parents=True)
            (out / "Impl.lean").write_text(verify.HEADER + f"-- v{number}\n" + verify.FOOTER, encoding="utf-8")
            return {"ok": failures[number] is not None, "rounds": min(2, repairs + 1), "prompt_tokens": 10,
                    "completion_tokens": 3, "llm_seconds": 7}

        def check(endpoint, round_dir, inputs):
            count = failures[int(round_dir.name.split("_")[1])]
            if count == "broken":
                raise RuntimeError("verifier failed")
            bad = {"case": "c", "difference": {"response": {"python": response(500), "lean": response(200)}}}
            return {"passed": 5 - count, "failed": [bad] * count}

        client = type("Client", (), {"model": "fake"})()
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, "translate", translate), \
                patch.object(verify, "judge", lambda *_: (False, {}, "errors")):
            result = verify.verify_endpoint(client, {"endpoint": "home"}, Path(tmp), rounds, repairs, 1, [], SOURCE, check,
                                            max_calls=max_calls)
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
        self.assertTrue(result["ok"])

    def test_max_calls_covers_the_repairs_of_every_round(self):
        result, _, _ = self.run_loop([3, 2, 1, 0], 10, repairs=4, max_calls=5)
        self.assertEqual(self.allowed, [4, 2, 0])       # 5 calls left, then 3, then 1
        self.assertEqual(result["model_calls"], 5)
        self.assertFalse(result["verified"])

    def test_starts_from_an_existing_translation(self):
        """Round 0 costs what its log says and asks for nothing; its errors or mismatches open round 1."""
        verdicts = []

        def translate(client, task, out, repairs, timeout, context):
            contexts.append(context)
            out.mkdir(parents=True)
            (out / "Impl.lean").write_text(verify.HEADER + "-- corrected\n" + verify.FOOTER, encoding="utf-8")
            return {"ok": True, "rounds": 2, "prompt_tokens": 10, "completion_tokens": 3, "llm_seconds": 7}

        def judge(impl, body, task, timeout):
            return verdicts[0], {"lake_ok": verdicts[0]}, "LAKE ERRORS"

        def check(endpoint, round_dir, inputs):
            count = 0 if perfect or round_dir.name == "round_1" else 2
            bad = {"case": "c", "difference": {"response": {"python": response(500), "lean": response(200)}}}
            return {"passed": 5 - count, "failed": [bad] * count}

        client = type("Client", (), {"model": "fake"})()
        for compiles, perfect, told, calls in ((False, False, "LAKE ERRORS", 3), (True, False, "2 of 5", 3), (True, True, None, 1)):
            contexts, verdicts[:] = [], [compiles]
            with tempfile.TemporaryDirectory() as tmp, patch.object(verify, "translate", translate), \
                    patch.object(verify, "judge", judge):
                start = Path(tmp, "start")
                (start / "home").mkdir(parents=True)
                (start / "home/Impl.lean").write_text(verify.HEADER + "-- direct\n" + verify.FOOTER, encoding="utf-8")
                (start / "home/log.json").write_text(json.dumps({
                    "model": "fake", "rounds": 1, "llm_seconds": 60, "prompt_tokens": 100, "completion_tokens": 20}))
                result = verify.verify_endpoint(client, {"endpoint": "home"}, Path(tmp, "out"), 5, 2, 1, [], SOURCE,
                                                check, start)
                final = Path(tmp, "out/final/home/Impl.lean").read_text(encoding="utf-8")
            self.assertTrue(result["verified"])
            self.assertEqual(result["model_calls"], calls)
            self.assertEqual(result["prompt_tokens"], 110 if told else 100)
            self.assertEqual(len(contexts), 1 if told else 0)
            self.assertIn("-- corrected" if told else "-- direct", final)
            if told:
                self.assertIn("-- direct", contexts[0][0]["content"])
                self.assertIn(told, contexts[0][1]["content"])

    def test_every_call_is_paid_for(self):
        """Rounds that do not compile, and an endpoint whose verifier breaks, keep their cost."""
        for failures, rounds in (([None, None, None], 3), ([3, None, "broken", 0], 3)):
            result, _, _ = self.run_loop(failures, 5 if "broken" in failures else 3)
            self.assertFalse(result["verified"])
            self.assertEqual([result[k] for k in verify.COST], [10 * rounds, 3 * rounds, 2 * rounds, 7 * rounds])
        self.assertFalse(self.run_loop([None], 1)[0]["ok"])


class CostTest(unittest.TestCase):
    def test_totals(self):
        translated = {"endpoint": "a", "ok": False, "rounds": 3, "prompt_tokens": 5, "completion_tokens": 1, "llm_seconds": 9}
        verified = {"endpoint": "b", "ok": True, "verified": True, "rounds": [{}, {}], "prompt_tokens": 7,
                    "completion_tokens": 2, "model_calls": 4, "llm_seconds": 8}
        total = verify.collect([translated, verified])
        self.assertEqual({k: v for k, v in total.items() if k != "endpoints"},
                         {"completed": 2, "ok": 1, "fail": 1, "verified": 1, "prompt_tokens": 12, "completion_tokens": 3,
                          "total_tokens": 15, "model_calls": 7, "llm_seconds": 17})
        self.assertEqual(total["endpoints"][1]["rounds"], 2)


if __name__ == "__main__":
    unittest.main()
