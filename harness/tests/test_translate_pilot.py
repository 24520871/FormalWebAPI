"""Prompt override and bounded repair loop without calling a model or Lean."""
import json
import os
import re
import sys
import tempfile
import unittest
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from harness import translate
from harness.interfaces import Endpoint, Settings
from harness.llm_client import MalformedCompletionError


class ScriptedClient:
    model = "mock-model"
    last_meta = {"usage": {"prompt_tokens": 11, "completion_tokens": 7}}

    def __init__(self):
        self.calls = []

    def complete(self, messages, *, json_mode):
        self.calls.append((messages, json_mode))
        match = re.search(r"# Write `def (\w+) : (.*?)`", messages[1]["content"]) if len(messages) > 1 else None
        name, signature = match.groups() if match else ("handleHome", "Unit → Common.State → Common.ApiResponse × Common.State")
        return f"```lean\ndef {name} : {signature} := by\n  trivial\n```"


class TranslateTests(unittest.TestCase):
    def test_agx_translation_enables_stream_without_changing_other_clients(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                sys, "argv", ["translate", "--only", "home", "--out", directory]), patch.dict(
                    os.environ, {"WEBAPI_MODEL_API_KEY": "fake-secret"}), patch.object(
                        translate, "load_settings",
                        return_value=Settings(Endpoint("qwen4-35b-a3b-agx", "http://127.0.0.1/v1"))), patch.object(
                            translate, "ChatClient", return_value=ScriptedClient()) as client, patch.object(
                                translate, "lean_check", return_value=(True, "")):
            self.assertEqual(translate.main(), 0)
            self.assertTrue(client.call_args.kwargs["stream"])

    def test_extracts_fenced_or_bare_declaration_but_not_explanation_or_wrong_name(self):
        definition = "def handleHome : Nat := 1"
        self.assertEqual(translate.extract_declaration(definition, "handleHome"), definition)
        self.assertEqual(translate.extract_declaration("```lean4\n" + definition + "\n```", "handleHome"),
                         definition)
        self.assertEqual(translate.extract_declaration("```\n" + definition + "\n```", "handleHome"),
                         definition)
        self.assertIsNone(translate.extract_declaration("Here is code:\n" + definition, "handleHome"))
        self.assertIsNone(translate.extract_declaration(definition, "handleMe"))
        self.assertIsNone(translate.extract_declaration("```lean\nimport Foo\n" + definition + "\n```",
                                                       "handleHome"))
        self.assertIsNone(translate.extract_declaration("```lean\n" + definition + "\ndef other := 2\n```",
                                                       "handleHome"))

    def test_unfenced_reply_is_compiled_and_repaired_without_extra_guidance(self):
        task = translate.load_tasks()["user_update_email"]
        client = ScriptedClient()
        client.complete = lambda messages, *, json_mode: (
            "def handleUpdateEmail : Common.UpdateRequest → Common.State → "
            "Common.ApiResponse × Common.State := by\n  trivial")
        feedbacks = []
        def lean_check(path, timeout):
            feedbacks.append(path.read_text())
            if len(feedbacks) == 1:
                return False, "Impl.lean:9:2: error: invalid escape sequence"
            return True, ""
        with tempfile.TemporaryDirectory() as directory, patch.object(
                translate, "lean_check", side_effect=lean_check):
            out = Path(directory) / "email"
            result = translate.translate(client, task, out, repairs=1, timeout=1)
            self.assertTrue(result["ok"])
            self.assertEqual(result["rounds"], 2)
            self.assertEqual(sorted(x.name for x in (out / "rounds").iterdir()),
                             ["round-000.lean", "round-001.lean"])
            self.assertIn("def handleUpdateEmail", (out / "Impl.lean").read_text())
        self.assertEqual(len(feedbacks), 3)  # two Impl checks and the new signature check

    def test_malformed_gateway_reply_retries_twice_without_spending_repair_rounds(self):
        task = translate.load_tasks()["user_update_email"]
        client = ScriptedClient()
        def malformed(*args, **kwargs):
            client.calls.append((args, kwargs))
            raise MalformedCompletionError("Malformed chat completion response (choices=missing)")
        client.complete = malformed
        with tempfile.TemporaryDirectory() as directory, patch.object(
                translate.time, "sleep") as pause, patch.object(
                    translate, "lean_check", side_effect=AssertionError("Lean should not run")):
            result = translate.translate(client, task, Path(directory) / "email", repairs=4, timeout=1)
            self.assertEqual(len(client.calls), 2)
            pause.assert_called_once_with(15)
            self.assertFalse(result["ok"])
            self.assertEqual(result["rounds"], 1)
            self.assertIn("attempts=2", json.loads(
                (Path(directory) / "email/log.json").read_text())["attempts"][0]["error"])

    def test_malformed_gateway_reply_can_recover_on_second_request(self):
        client = ScriptedClient()
        good = client.complete
        def scripted(*args, **kwargs):
            if not client.calls:
                client.calls.append((args, kwargs))
                raise MalformedCompletionError("Malformed chat completion response (choices=empty)")
            return good(*args, **kwargs)
        client.complete = scripted
        with patch.object(translate.time, "sleep") as pause:
            self.assertIn("def handleHome", translate.ask(client, [{"role": "user", "content": "hello"}]))
            pause.assert_called_once_with(15)
            self.assertEqual(len(client.calls), 2)

    def test_all_tasks_match_verifier_endpoint_declarations(self):
        verifier = translate.BASE / "verification/differential/routes.py"
        spec = spec_from_file_location("vampi_routes_preflight", verifier)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        tasks = translate.load_tasks()
        self.assertEqual(set(tasks), set(module.endpoints()))
        for endpoint, route in module.endpoints().items():
            with self.subTest(endpoint=endpoint):
                task = tasks[endpoint]
                translate.build_prompt(task)
                self.assertEqual(task["expected_output"]["declarations"],
                                 [route["declaration"]])
                self.assertEqual(task["expected_output"]["signature"], route["signature"])

    def test_raw_handler_prompt_matches_processed_for_every_endpoint(self):
        for endpoint, task in translate.load_tasks().items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual(translate.build_prompt(task, raw_handler=True),
                                 translate.build_prompt(task))

    def test_raw_handler_mismatch_fails_before_model_request(self):
        task = translate.load_tasks()["book_get_details"]
        provenance = json.loads((translate.BASE / task["inputs"]["provenance"]).read_text())
        with tempfile.TemporaryDirectory() as directory:
            stale = Path(directory) / "handler.py"
            stale.write_text("def old_handler(): pass\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "differs from raw"):
                translate.handler_from_raw(provenance, stale)

    def test_update_email_task_builds_prompt_without_reference_impl(self):
        task = translate.load_tasks()["user_update_email"]
        prompt = translate.build_prompt(task)
        self.assertEqual(task["expected_output"]["declarations"], ["VampiFormal.V1.handleUpdateEmail"])
        self.assertIn("def handleUpdateEmail : Common.UpdateRequest", prompt)
        self.assertIn("validation before authentication", prompt)
        self.assertIn("# Handler (handler.py)", prompt)
        self.assertNotIn("V1_Vulnerable/Users.lean", prompt)

    def test_old_seed_task_rejected_before_run_creation(self):
        task = json.loads((translate.TASK_DIR / "task_vampi_001.json").read_text())
        with self.assertRaisesRegex(ValueError, "needs a translation task"):
            translate.build_prompt(task)

    def test_preflight_all_tasks_needs_no_key_or_model(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                sys, "argv", ["translate", "--check-tasks", "--out", directory]), patch.dict(
                    os.environ, {"WEBAPI_MODEL_API_KEY": ""}), patch.object(
                        translate, "ChatClient", side_effect=AssertionError("unexpected model call")):
            self.assertEqual(translate.main(), 0)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_invalid_later_task_blocks_all_calls_and_creates_no_run(self):
        tasks = translate.load_tasks()
        bad = deepcopy(tasks["user_update_email"])
        bad["inputs"]["source_code"] = "missing-handler.py"
        with tempfile.TemporaryDirectory() as directory, patch.object(
                sys, "argv", ["translate", "--only", "home,user_update_email", "--out", directory]), patch.object(
                    translate, "load_tasks", return_value={"home": tasks["home"], "user_update_email": bad}), patch.object(
                        translate, "ChatClient", side_effect=AssertionError("unexpected model call")):
            with self.assertRaises(SystemExit) as error:
                translate.main()
            self.assertNotEqual(error.exception.code, 0)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_lake_fallback_uses_elan_and_drops_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            elan = Path(directory)
            (elan / "bin").mkdir()
            (elan / "bin/lake").write_text("fake binary")
            with patch.object(translate.shutil, "which", return_value=None), patch.dict(
                    os.environ, {"ELAN_HOME": directory, "WEBAPI_MODEL_API_KEY": "fake-secret"}), patch.object(
                        translate.subprocess, "run",
                        return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as process:
                self.assertEqual(translate.lean_check(Path("Impl.lean"), 1), (True, ""))
            argv, kwargs = process.call_args
            self.assertEqual(argv[0][0], str(elan / "bin/lake"))
            self.assertEqual(kwargs["env"]["ELAN_HOME"], directory)
            self.assertIn(str(elan / "bin"), kwargs["env"]["PATH"])
            self.assertNotIn("WEBAPI_MODEL_API_KEY", kwargs["env"])

    def test_instructions_are_attached_to_one_endpoint_and_repairs_keep_them(self):
        task = translate.load_tasks()["home"]
        prompt = translate.build_prompt(task, "Preserve this endpoint's status.")
        self.assertIn("handler.py", prompt)
        self.assertIn("Preserve this endpoint's status.", prompt)
        client = ScriptedClient()
        with tempfile.TemporaryDirectory() as directory, patch.object(
                translate, "lean_check", side_effect=[(False, "first Lean error"), (True, ""), (True, "")]):
            output = Path(directory) / "home"
            result = translate.translate(
                client, task, output, repairs=1, timeout=1,
                instructions="Preserve this endpoint's status.")
            self.assertTrue(result["ok"])
            self.assertEqual(result["rounds"], 2)
            self.assertEqual(len(result["prompt_sha256"]), 64)
            self.assertIn("def handleHome", (output / "Impl.lean").read_text())
            self.assertEqual(json.loads((output / "log.json").read_text())["rounds"], 2)
            self.assertEqual(sorted(p.name for p in (output / "rounds").iterdir()),
                             ["round-000.lean", "round-001.lean"])
            self.assertEqual(json.loads((output / "log.json").read_text())["attempts"][1]["source_file"],
                             "rounds/round-001.lean")
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(all(json_mode is False for _, json_mode in client.calls))
        self.assertIn("Preserve this endpoint's status.", client.calls[1][0][1]["content"])
        self.assertIn("first Lean error", client.calls[1][0][-1]["content"])

    def test_compiler_infrastructure_failure_does_not_spend_repairs(self):
        task = translate.load_tasks()["home"]
        client = ScriptedClient()
        with tempfile.TemporaryDirectory() as directory, patch.object(
                translate, "lean_check", return_value=(False, "lake failed to run: missing")):
            output = Path(directory) / "home"
            result = translate.translate(client, task, output, repairs=4, timeout=1)
            self.assertFalse(result["ok"])
            self.assertEqual(result["rounds"], 1)
            self.assertEqual(len(client.calls), 1)
            self.assertIn("compiler infrastructure", json.loads(
                (output / "log.json").read_text())["attempts"][0]["error"])

    def test_repeating_same_output_root_keeps_runs_and_endpoint_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "pilot-home-2/home/Impl.lean"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("existing result", encoding="utf-8")
            settings = Settings(Endpoint("mock-model", "http://127.0.0.1/v1"))
            argv = ["translate", "--only", "home,user_me", "--out", str(root),
                    "--instruction-file", "harness/prompts/translate_one_endpoint.md"]
            with patch.object(sys, "argv", argv), patch.dict(
                    os.environ, {"WEBAPI_MODEL_API_KEY": "fake-secret"}), patch.object(
                        translate, "load_settings", return_value=settings), patch.object(
                            translate, "ChatClient", return_value=ScriptedClient()), patch.object(
                                translate, "lean_check", return_value=(True, "")):
                self.assertEqual(translate.main(), 0)
                self.assertEqual(translate.main(), 0)
            runs = sorted(p for p in root.iterdir() if p.is_dir())
            runs = [p for p in runs if p.name.startswith("run-")]
            self.assertEqual(len(runs), 2)
            self.assertEqual(legacy.read_text(encoding="utf-8"), "existing result")
            for run in runs:
                self.assertEqual(len((run / "summary.jsonl").read_text().splitlines()), 2)
                for endpoint in ("home", "user_me"):
                    self.assertTrue((run / endpoint / "Impl.lean").is_file())
                    self.assertTrue((run / endpoint / "log.json").is_file())
                    self.assertTrue((run / endpoint / "rounds/round-000.lean").is_file())


if __name__ == "__main__":
    unittest.main()
