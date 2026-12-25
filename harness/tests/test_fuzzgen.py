"""The generator loop without a model: what is sent, what is refused, and one full round on the real app."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import fuzzgen
from harness.llm_client import EmptyContentError

sys.path.insert(0, str(fuzzgen.DIFFERENTIAL))
import generate  # noqa: E402

ROUTES = fuzzgen.load_routes()
USER = {"id": 1, "username": "u", "password": "p", "email": "e", "admin": False}
HOME = '''import string
@st.composite
def case(draw):
    title = draw(st.text(string.ascii_lowercase, max_size=6))
    return {"fixture": {"users": [], "books": [{"id": 1, "book_title": title, "secret_content": "s", "user_id": None}]},
            "params": {}, "auth": None}
'''


class Client:
    model, temperature, max_tokens, last_meta = "fake", 0.2, 10, {"usage": {"prompt_tokens": 1}}

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def complete(self, messages, json_mode):
        self.sent.append(messages)
        reply = self.replies[len(self.sent) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


class LeakTest(unittest.TestCase):
    def test_every_prompt_is_clean_and_built_from_app_files_only(self):
        allowed = (fuzzgen.APP, fuzzgen.PROCESSED / "endpoints", fuzzgen.PROCESSED / "schema")
        for route in ROUTES.values():
            fuzzgen.guard([{"role": "system", "content": fuzzgen.SYSTEM},
                           {"role": "user", "content": fuzzgen.build_prompt(route)}])
            for path in fuzzgen.prompt_files(route):
                self.assertTrue(any(root in path.parents for root in allowed), path)
                self.assertNotEqual(path.suffix, ".lean")

    def test_guard_refuses_the_lean_side(self):
        library = (fuzzgen.BASE / "formal_ground_truth/VampiFormal/Common/State.lean").read_text(encoding="utf-8")
        for text in (library, "def handleLogin", "```lean\nx```", "results/raw_outputs/x", "Impl.lean", "your translation"):
            with self.assertRaises(SystemExit):
                fuzzgen.guard([{"role": "user", "content": text}])

    def test_nothing_is_sent_when_the_prompt_leaks(self):
        client = Client("x")
        with tempfile.TemporaryDirectory() as tmp, patch.object(fuzzgen, "build_prompt", lambda r: "open VampiFormal"):
            with self.assertRaises(SystemExit):
                fuzzgen.generate(client, ROUTES["home"], Path(tmp), 1, 0, 10)
        self.assertEqual(client.sent, [])


class PromptTest(unittest.TestCase):
    def test_only_the_code_the_endpoint_uses(self):
        login = fuzzgen.build_prompt(ROUTES["auth_login"])
        for text in ("def login_user", "def encode_auth_token", "def error_message_helper", "login_user_schema = {", "db.Column"):
            self.assertIn(text, login)
        for text in ("def delete_user", "def decode_auth_token", "add_book_schema"):
            self.assertNotIn(text, login)
        book = fuzzgen.build_prompt(ROUTES["book_create"])
        for text in ("def add_new_book", "def token_validator", "def decode_auth_token", "add_book_schema = {"):
            self.assertIn(text, book)

    def test_every_function_in_scope_is_sent_whole(self):
        for route in ROUTES.values():
            prompt = fuzzgen.build_prompt(route)
            for function in fuzzgen.SCOPE.scope(route["view"], route["function"]):
                source = fuzzgen.read(fuzzgen.APP / function.file).split("\n")
                self.assertIn("\n".join(source[function.node.lineno - 1:function.node.end_lineno]), prompt, function.name)


class StrategyTest(unittest.TestCase):
    def test_unsafe_code_is_refused(self):
        for code in ("import os", "from pathlib import Path", "open('x')", "().__class__", "import hypothesis, subprocess",
                     "getattr(st, 'x')", "eval('1')"):
            with self.assertRaises(ValueError, msg=code):
                generate.load_strategy(code)

    def check(self, endpoint="user_delete", **changes):
        case = {"fixture": {"users": [USER], "books": []}, "params": {"username": "u"},
                "auth": {"jwt": {"sub": "u", "key": "random", "alg": "HS256", "exp": 3600}}, **changes}
        return generate.check_case(case, ROUTES[endpoint])

    def test_valid_case(self):
        case = self.check()
        self.check(auth={"raw": "Bearer\tx"})
        self.assertEqual((case["method"], case["path"]), ("DELETE", "/users/v1/{username}"))
        self.assertNotIn("body", case)

    def test_invalid_cases(self):
        twice = {"users": [USER, {**USER, "id": 2}], "books": []}
        for changes in ({"fixture": twice}, {"fixture": {"users": []}}, {"params": {}}, {"params": {"username": 1}},
                        {"body": {}}, {"auth": {"raw": "a\nb"}}, {"auth": {"raw": "\u00e9"}}, {"auth": {"jwt": {"key": "k", "alg": "HS256", "exp": 1}}},
                        {"choices": [1, 2, 3]}, {"params": {"username": "\ud800"}}, {"extra": 1}):
            with self.assertRaises(ValueError, msg=str(changes)):
                self.check(**changes)
        with self.assertRaises(ValueError):
            generate.check_case({"fixture": {"users": [], "books": []}, "body": {"a": 1.5}}, ROUTES["auth_login"])


class LoopTest(unittest.TestCase):
    def loop(self, *replies, apps=(), calls=5):
        """Fake app reports: (missing lines, reached of 100)."""
        reports = iter(apps)

        def app(attempt, route):
            missing, reached = next(reports)
            return {"inputs": 100, "reached": reached, "missing_lines": missing, "missing_branches": [], "outcomes": {}}

        client = Client(*replies)

        def run(attempt, route, seed, count):
            code = (attempt / "strategy.py").read_text(encoding="utf-8")
            if "broken" in code:
                return {"error": "TypeError: " + code.strip()}
            (attempt / "cases.jsonl").write_text(code, encoding="utf-8")
            return {"drawn": 100, "kept": 100, "dropped": {}}

        with tempfile.TemporaryDirectory() as tmp:
            log = fuzzgen.generate(client, ROUTES["user_delete"], Path(tmp), calls, 0, 100, run, app)
            self.assertEqual(Path(tmp, "cases.jsonl").read_text(encoding="utf-8"), Path(tmp, "strategy.py").read_text(encoding="utf-8"))
            attempts = [(json.loads((p / "messages.json").read_text(encoding="utf-8")), (p / "reply.txt").is_file())
                        for p in sorted(Path(tmp, "attempts").iterdir())]
            return log, client, Path(tmp, "strategy.py").read_text(encoding="utf-8"), attempts

    def test_feedback_quotes_the_source_and_the_best_answer_is_kept(self):
        code = "```python\n# {}\n```".format
        log, client, best, attempts = self.loop(
            code("a"), code("b"), code("c"), calls=3,
            apps=[(["delete_user:213", "User.delete_user:93"], 95), (["delete_user:213"], 95), (["delete_user:213"], 50)])
        self.assertEqual((log["best_call"], log["calls"], log["good"]), (1, 3, False))
        self.assertIn("# b", best)
        text = client.sent[1][-1]["content"]
        self.assertIn("`if bool(User.delete_user(username)):`", text)
        self.assertIn("`done = User.query.filter_by(username=username).delete()`", text)
        self.assertEqual([m for m, _ in attempts], client.sent)        # the log is what was sent, word for word
        self.assertEqual(len(client.sent[2]), 4)                       # history does not grow

    def test_empty_worse_and_broken_answers_go_back_to_the_best(self):
        code = "```python\n# {}\n```".format
        log, client, best, _ = self.loop(
            code("good"), EmptyContentError("empty"), code("broken one"), code("worse"), "no code", code("done"), calls=8,
            apps=[(["delete_user:213"], 95), (["delete_user:213", "delete_user:222"], 95), ([], 95)])
        self.assertEqual((log["calls"], log["best_call"], log["good"]), (6, 5, True))
        for sent, expected in zip(client.sent[2:], ("was empty", "broken one", "Only Admins", "no complete")):
            self.assertIn("# good", sent[2]["content"])
            self.assertIn("`if bool(User.delete_user(username)):`", sent[-1]["content"])
            self.assertIn(expected, sent[-1]["content"])

    def test_broken_answers_are_corrected_from_the_latest(self):
        code = "```python\n# {}\n```".format
        _, client, _, _ = self.loop(code("broken 1"), code("broken 2"), code("ok"), apps=[([], 95)])
        self.assertIn("broken 2", client.sent[2][2]["content"])

    def test_connection_errors_are_retried_and_a_refused_key_is_not(self):
        with patch.object(fuzzgen, "RETRY_WAIT", 0):
            log, _, _, _ = self.loop(RuntimeError("stream broken"), "```python\nx\n```", apps=[([], 95)])
            self.assertEqual((log["calls"], log["good"]), (2, True))
        with tempfile.TemporaryDirectory() as tmp:
            log = fuzzgen.generate(Client(RuntimeError("HTTP 401: x")), ROUTES["home"], Path(tmp), 5, 0, 10)
        self.assertEqual((log["calls"], log["best_call"]), (1, None))

    def test_stops_when_good(self):
        log, client, _, _ = self.loop("no code", "```python\nx\n```", apps=[([], 95)])
        self.assertEqual((log["calls"], log["good"], log["best_call"]), (2, True, 1))


@unittest.skipUnless(fuzzgen.PYTHON.is_file(), "needs benchmarks/vampi/.venv")
class RealRunTest(unittest.TestCase):
    def test_home_and_errors_without_paths(self):
        broken = "```python\n@st.composite\ndef case(draw):\n    return 1 // 0\n```"
        client = Client(broken, f"```python\n{HOME}```")
        with tempfile.TemporaryDirectory() as tmp:
            log = fuzzgen.generate(client, ROUTES["home"], Path(tmp), 3, 0, 80)
            self.assertEqual((log["calls"], log["good"], log["never_taken"]), (2, True, []))
            text = client.sent[1][-1]["content"]
            self.assertIn("ZeroDivisionError", text)
            self.assertIn("line 3, in case", text)
            self.assertNotIn("FormalWebAPI", text)
            self.assertNotIn("fuzzgen-", text)
            attempt = Path(tmp, "attempts/1")
            first = (attempt / "cases.jsonl").read_bytes()
            fuzzgen.run_strategy(attempt, ROUTES["home"], 0, 80)
            self.assertEqual(first, (attempt / "cases.jsonl").read_bytes())       # same seed, same file


if __name__ == "__main__":
    unittest.main()
