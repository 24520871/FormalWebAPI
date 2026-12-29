import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import heldout


def case(name, username="a", **extra):
    return {"name": name, "method": "GET", "path": "/users/v1/{username}", "params": {"username": username},
            "fixture": {"users": [], "books": []}, **extra}


def lines(path, cases):
    path.write_text("".join(json.dumps(c) + "\n" for c in cases), encoding="utf-8")


def result(passed, total=10):
    return {"passed": passed, "total": total, "mismatches": {}}


class CheckTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.frozen, self.dev = Path(folder.name, "frozen"), Path(folder.name, "dev.jsonl")
        self.frozen.mkdir()
        lines(self.dev, [case("dev", "seen")])
        route = {"endpoint": "user_get_details", "method": "GET", "path": "/users/v1/{username}"}
        patcher = patch.object(heldout, "load_routes", lambda: {"user_get_details": route})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dev_and_repeated_inputs_are_found_whatever_their_name_and_dropped(self):
        lines(self.frozen / "a.jsonl", [case("1", "seen", auth=None), case("2", "new"), case("3", "new")])
        self.assertIn("1 repeated input(s) and 1 also in a dev set", heldout.check(self.frozen, [self.dev])[-1])
        self.assertEqual(heldout.check(self.frozen, [self.dev], drop=True), [])
        self.assertEqual([c["name"] for c in heldout.rows(self.frozen / "a.jsonl")], ["2"])

    def test_null_body_differs_from_no_body(self):
        self.assertNotEqual(heldout.key(case("1")), heldout.key(case("1", body=None)))

    def test_bad_format_unknown_route_and_missing_endpoint_are_problems(self):
        lines(self.frozen / "a.jsonl", [case("1", choices=[1, 2, 3]), {**case("2"), "path": "/nope"}])
        problems = "\n".join(heldout.check(self.frozen, [self.dev]))
        self.assertIn("choices", problems)
        self.assertIn("no such route", problems)
        lines(self.frozen / "a.jsonl", [])
        self.assertIn("user_get_details: no held-out input", heldout.check(self.frozen, [self.dev]))

    def test_a_frozen_set_cannot_be_rewritten(self):
        lines(self.frozen / "a.jsonl", [case("1", "new")])
        (self.frozen / "MANIFEST.json").write_text("{}", encoding="utf-8")
        self.assertIn("already frozen", heldout.check(self.frozen, [self.dev], drop=True)[0])
        with self.assertRaises(SystemExit):
            heldout.freeze(self.frozen)


class CommittedTest(unittest.TestCase):
    def test_scoring_needs_a_committed_unchanged_set(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(heldout, "ROOT", Path(tmp)):
            def git(*args):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
                               cwd=tmp, check=True, capture_output=True)
            frozen = Path(tmp, "frozen")
            frozen.mkdir()
            git("init")
            lines(frozen / "a.jsonl", [case("1")])
            for expected in ("is not frozen", "commit"):
                with self.assertRaisesRegex(SystemExit, expected):
                    heldout.require_committed(frozen)
                heldout.tool("inputs").freeze(frozen)
            git("add", "."), git("commit", "-m", "freeze")
            self.assertRegex(heldout.require_committed(frozen), r"^[0-9a-f]{40}$")
            lines(frozen / "a.jsonl", [case("1", "changed")])
            with self.assertRaisesRegex(SystemExit, "changed after freezing"):
                heldout.require_committed(frozen)


class ScoreTest(unittest.TestCase):
    def test_rejected_translations_stay_in_the_denominator(self):
        summary = heldout.summarise([
            {"endpoint": "a", "accepted": True, "dev": result(10), "heldout": result(10)},
            {"endpoint": "b", "accepted": True, "dev": result(10), "heldout": result(40, 80)},
            {"endpoint": "c", "accepted": True, "dev": result(4), "heldout": result(5)},
            {"endpoint": "d", "accepted": False, "dev": None, "heldout": None}])
        self.assertEqual((summary["accepted"], summary["perfect_dev"], summary["perfect_heldout"]), (3, 2, 1))
        self.assertEqual(summary["perfect_dev_only"], ["b"])
        self.assertEqual((summary["pass_rate_dev"], summary["pass_rate_heldout"], summary["gap"]), (60.0, 50.0, 10.0))

    def test_run_is_scored_on_both_sets_and_keeps_no_value(self):
        calls = []

        def verifier(endpoint, folder, inputs):
            calls.append(inputs)
            bad = {"case": "SECRET", "pattern": "500 -> 200", "difference": "SECRET"}
            entry = {"passed": 3, "failed": [bad] if "held" in inputs[0].name else []}
            (folder / endpoint / "report.json").write_text(json.dumps({endpoint: entry}), encoding="utf-8")
            return entry

        with tempfile.TemporaryDirectory() as tmp, patch.object(heldout, "ROOT", Path(tmp)):
            for name in ("good", "same", "bad"):
                Path(tmp, "run", name).mkdir(parents=True)
                Path(tmp, "run", name, "Impl.lean").write_text("bad" if name == "bad" else "good", encoding="utf-8")
            dev, held = Path(tmp, "dev.jsonl"), Path(tmp, "held.jsonl")
            dev.write_text("1"), held.write_text("2")
            run = {"name": "r", "method": "m", "translations": "run", "dev": ["dev.jsonl"]}
            accept = lambda impl, body, task, timeout: ("bad" not in impl.read_text(encoding="utf-8"), {}, "")
            for _ in range(2):      # the second call reuses the reports
                scored = heldout.score_run(run, dict.fromkeys(("good", "bad", "missing")), [held], 1, Path(tmp, "work"), verifier, accept)
            again = heldout.score_run(run, dict.fromkeys(("good",)), [], 1, Path(tmp, "work"), verifier, accept)
        self.assertEqual(calls, [[dev], [held]])      # neither the repeat nor the dev-only pass tested anything again
        self.assertEqual([e["heldout"] for e in again], [None])
        table = heldout.dev_table([("r", heldout.summarise(again))])
        self.assertIn("100.0%", table)
        self.assertNotIn("gap", table)
        self.assertEqual([e["accepted"] for e in scored], [True, False, False])
        self.assertEqual(scored[0]["heldout"], {"passed": 3, "total": 4, "mismatches": {"500 -> 200": 1}})
        text = heldout.report({"scored_at": "t", "heldout": {"commit": "c" * 40},
                               "runs": [{**run, "summary": heldout.summarise(scored), "endpoints": scored}]})
        self.assertIn("r, `good`: held-out 3/4", text)
        self.assertNotIn("SECRET", json.dumps(scored) + text)


if __name__ == "__main__":
    unittest.main()
