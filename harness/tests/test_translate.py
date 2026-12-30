import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import translate
from harness.translate import forbidden_words


class ForbiddenWordsTest(unittest.TestCase):
    def test_keywords_are_reported(self):
        body = "axiom bad : False\ndef f : Nat := sorry\npartial def g : Nat := by admit"
        self.assertEqual(forbidden_words(body), ["admit", "axiom", "partial", "sorry"])

    def test_strings_comments_and_identifiers_are_ignored(self):
        body = 'def f := "sorry -- not code" -- axiom\n/- admit\n unsafe -/\ndef admitted := x.partial'
        self.assertEqual(forbidden_words(body), [])

    def test_code_after_a_string_with_comment_marker_is_checked(self):
        self.assertEqual(forbidden_words('def f := ("--", sorry)'), ["sorry"])


class PromptHashTest(unittest.TestCase):
    def test_prompt_hash_covers_base_messages_only(self):
        task = {"endpoint": "home"}
        with patch.object(translate, "build_prompt", lambda t: "TASK"):
            digest = translate.prompt_sha256(task)
            self.assertEqual(digest, translate.prompt_sha256(task))
            self.assertEqual(len(digest), 64)
            expected = translate.messages_sha256(
                [{"role": "system", "content": translate.SYSTEM}, {"role": "user", "content": "TASK"}])
            self.assertEqual(digest, expected)
            with patch.object(translate, "build_prompt", lambda t: "OTHER"):
                self.assertNotEqual(digest, translate.prompt_sha256(task))

    def test_prompt_meta_lists_every_endpoint(self):
        tasks = {"home": {"endpoint": "home"}, "user_me": {"endpoint": "user_me"}}
        with patch.object(translate, "build_prompt", lambda t: t["endpoint"]):
            meta = translate.prompt_meta(tasks, ["home", "user_me"])
        self.assertEqual(meta["protocol"], "v1")
        self.assertEqual(meta["prompt_source"], "harness/translate.py: SYSTEM + build_prompt(task)")
        self.assertEqual(len(meta["system_sha256"]), 64)
        self.assertEqual(set(meta["prompt_sha256"]), {"home", "user_me"})
        self.assertEqual(len(set(meta["prompt_sha256"].values())), 2)

    def test_translate_log_includes_prompt_hash(self):
        class Client:
            model, temperature, max_tokens, last_meta = "fake", 0.2, 10, {"usage": {"prompt_tokens": 1}}

            def complete(self, messages, json_mode):
                return "```lean\n-- ok\n```"

        task = {"endpoint": "home", "expected_output": {"declarations": ["VampiFormal.V1.h"], "signature": "Unit"}}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(translate, "build_prompt", lambda t: "TASK"), \
                patch.object(translate, "lean_check", lambda path, timeout: (True, "")), \
                patch.object(translate, "interface_check", lambda path, task, timeout: (True, "")):
            result = translate.translate(Client(), task, Path(tmp), 0, 1)
            logged = json.loads(Path(tmp, "log.json").read_text(encoding="utf-8"))
        expected = translate.messages_sha256(
            [{"role": "system", "content": translate.SYSTEM}, {"role": "user", "content": "TASK"}])
        self.assertEqual(result["prompt_sha256"], expected)
        self.assertEqual(logged["prompt_sha256"], expected)


class AttemptLogTest(unittest.TestCase):
    def test_every_round_is_kept(self):
        replies = ["first\n```lean\n-- v0\n```", "no code", "```lean\n-- v2\n```"]
        sent = []

        class Client:
            model, temperature, max_tokens, last_meta = "fake", 0.2, 10, {"model": "served", "usage": {"prompt_tokens": 1}}

            def complete(self, messages, json_mode):
                sent.append(messages)
                return replies[len(sent) - 1]

        task = {"endpoint": "home", "expected_output": {"declarations": ["VampiFormal.V1.h"], "signature": "Unit"}}
        checks = iter([(False, "bad"), (True, ""), (True, "")])      # v0; v2 and its interface
        with tempfile.TemporaryDirectory() as tmp, patch.object(translate, "build_prompt", lambda t: "TASK"), \
                patch.object(translate, "lean_check", lambda path, timeout: next(checks)):
            stale = Path(tmp, "attempts/7")
            stale.mkdir(parents=True)
            result = translate.translate(Client(), task, Path(tmp), 4, 1)
            self.assertTrue(result["ok"])
            self.assertEqual((result["rounds"], result["temperature"]), (3, 0.2))
            self.assertFalse(stale.exists())
            for number, text in enumerate(replies):
                attempt = Path(tmp, "attempts", str(number))
                self.assertEqual((attempt / "reply.txt").read_text(encoding="utf-8"), text)
                self.assertEqual(json.loads((attempt / "messages.json").read_text(encoding="utf-8")), sent[number])
            self.assertIn("-- v0", Path(tmp, "attempts/0/Impl.lean").read_text(encoding="utf-8"))
            self.assertFalse(Path(tmp, "attempts/1/Impl.lean").exists())
            self.assertIn("-- v2", Path(tmp, "Impl.lean").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
