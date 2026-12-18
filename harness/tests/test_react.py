"""Offline tests: no SDK, network, model credentials, or trusted proofs."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from harness.agent_loop import decision, decision_metadata, model_compile_observation, run_agent
from harness.guidance import TASK_GUIDANCE
from harness.llm_client import EmptyContentError, TransientModelError
from harness.interfaces import Budget, Endpoint, Settings
from harness.llm_client import ChatClient
from harness.react import configure_qwen_runtime, execution_status, public_t1_sources
from harness.safety import workspace_path
from harness.tools import WorkspaceTools, clip, forbidden_lean_construct, lean_code_only, lean_placeholder_hole


class ScriptedClient:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.messages = []
        self.timeout = 60

    def complete(self, messages):
        self.messages.append([item.copy() for item in messages])
        return next(self.replies)


def reply(action, **args):
    return json.dumps({"thought": "Inspect and react", "action": action, "args": args})


class ReActTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "task.json").write_text('{"task":"proof"}')
        self.questions = []

        def confirm(question):
            self.questions.append(question)
            return True

        self.tools = WorkspaceTools(self.root, confirm=confirm, protected={"task.json"})

    def test_multistep_and_observation(self):
        client = ScriptedClient(
            reply("list_dir", path="."),
            reply("read_file", path="task.json", start_line=1, end_line=1),
            reply("run_command", command="pwd"),
            reply("finish", answer="Đã xem workspace."),
        )
        result = run_agent(client, self.tools, "Kiểm tra task.")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["steps"]), 3)
        self.assertIn("[Observation | step 2/15 | action=read_file]",
                      client.messages[2][-1]["content"])
        self.assertIn("1: ", client.messages[2][-1]["content"])
        self.assertEqual(len(self.questions), 1)

    def test_invalid_json_repair_and_tool_error_recovery(self):
        client = ScriptedClient(
            "not json",
            "```json\n" + reply("read_file", path="missing.lean") + "\n```",
            reply("list_dir", path="."),
            reply("finish", answer="Đã khắc phục lỗi."),
        )
        events = []
        result = run_agent(client, self.tools, "Kiểm tra.", log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("Invalid decision JSON", client.messages[1][-1]["content"])
        self.assertIn("missing.lean", client.messages[2][-1]["content"])
        invalid = events[0]
        self.assertEqual(invalid["action"], "invalid_model_output")
        self.assertEqual(invalid["observation"]["raw_chars"], len("not json"))
        self.assertEqual(invalid["observation"]["schema"]["json_shape"], "not_plain_object")
        self.assertEqual(invalid["observation"]["schema"]["json_error"], "Expecting value")
        self.assertIsInstance(invalid["observation"]["schema"]["error_offset"], int)
        self.assertNotIn("not json", json.dumps(invalid))

    def test_invalid_schema_logs_only_shape_without_values(self):
        payload = json.dumps({"thought": "secret text", "action": "unsupported-secret-action",
                              "args": {"api_key": "sensitive"}, "extra": "private"})
        client = ScriptedClient(payload, reply("finish", answer="Done."))
        events = []
        result = run_agent(client, self.tools, "Submit.", log=events.append)
        self.assertEqual(result["status"], "completed")
        schema = events[0]["observation"]["schema"]
        self.assertEqual(schema, {
            "json_shape": "object", "has_thought": True, "has_args_object": True,
            "action_known": False, "has_extra_keys": True, "missing_keys": [],
        })
        self.assertEqual(schema, decision_metadata(payload))
        self.assertNotIn("sensitive", json.dumps(events))
        self.assertNotIn("secret", json.dumps(events))

    def test_every_model_response_logs_allowlisted_completion_metadata(self):
        client = ScriptedClient("not json", reply("finish", answer="Done."))
        client.model = "qwen4-35b-a3b"
        client.reasoning_effort = "off"
        client.max_tokens = 4096
        client.last_completion = {
            "model_reported": "served-qwen4", "finish_reason": "stop",
            "prompt_tokens": 48, "completion_tokens": 12, "reasoning_chars": 19,
            "reasoning": "private thought", "api_key": "sensitive",
        }
        events = []
        result = run_agent(client, self.tools, "Finish.", log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([e["action"] for e in events],
                         ["invalid_model_output", "finish"])
        self.assertEqual([e["completion"]["request_index"] for e in events], [1, 2])
        for event in events:
            completion = event["completion"]
            self.assertEqual(completion["requested_model"], "qwen4-35b-a3b")
            self.assertEqual(completion["model_reported"], "served-qwen4")
            self.assertEqual(completion["reasoning_effort"], "off")
            self.assertEqual(completion["completion_tokens"], 12)
            self.assertEqual(completion["reasoning_chars"], 19)
        self.assertNotIn("private thought", json.dumps(events))
        self.assertNotIn("sensitive", json.dumps(events))

    def test_empty_model_response_logs_attempt_metadata_without_body(self):
        client = ScriptedClient()
        client.model = "qwen4-35b-a3b"
        client.reasoning_effort = "low"
        client.last_completion = {"model_reported": "served-qwen4",
                                  "finish_reason": "length",
                                  "prompt_tokens": 80, "completion_tokens": 256}
        client.complete = Mock(side_effect=EmptyContentError("Model returned no content"))
        events = []
        result = run_agent(client, self.tools, "Finish.", log=events.append)
        self.assertEqual(result["status"], "empty_response")
        self.assertEqual(len(events), 3)
        self.assertEqual([e["completion"]["request_index"] for e in events], [1, 2, 3])
        self.assertTrue(all(e["action"] == "model_empty_response" for e in events))
        self.assertTrue(all(e["completion"]["finish_reason"] == "length" for e in events))

    def test_t1_accepts_only_standalone_lean_fence_for_writing(self):
        lean = "def handle (input : String) : String := input\n"
        fence = "```lean\n" + lean + "```"
        self.assertEqual(decision(fence, allow_lean=True)["args"]["content"], lean)
        with self.assertRaises(ValueError):
            decision(fence)
        with self.assertRaises(ValueError):
            decision("Explanation:\n" + fence, allow_lean=True)
        with self.assertRaises(ValueError):
            decision("```lean\n```", allow_lean=True)
        client = ScriptedClient(
            fence,
            reply("check_candidate"),
            reply("finish", answer="Checked."),
        )
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("compiled", "")
            popen.return_value.returncode = 0
            result = run_agent(client, tools, "T1.", max_steps=3,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual((self.root / "Candidate.lean").read_text(), lean)
        with self.assertRaises(ValueError):
            run_agent(client, self.tools, "T4.",
                      required_outputs=("Candidate.lean", "Counterexample.json"),
                      allow_lean_response=True)

    def test_t1_fence_only_rejects_json_writes_without_escaping_lean_in_history(self):
        lean = 'import Lean\n-- a JSON \\escape in a Lean string\n'
        fence = "```lean\n" + lean + "```"
        with self.assertRaisesRegex(ValueError, "standalone"):
            decision(reply("write_file", path="Candidate.lean", content=lean),
                     allow_lean=True, lean_fence_only=True)
        with self.assertRaisesRegex(ValueError, "standalone"):
            decision(reply("edit_file", path="Candidate.lean", old_text="x", new_text="y"),
                     allow_lean=True, lean_fence_only=True)
        self.assertEqual(decision(fence, allow_lean=True,
                                  lean_fence_only=True)["args"]["content"], lean)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content=lean),
            fence,
            reply("check_candidate"),
            reply("finish", answer="Checked."),
        )
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("", "")
            popen.return_value.returncode = 0
            result = run_agent(client, tools, "T1.", max_steps=3,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True, lean_fence_only=True)
        self.assertEqual(result["status"], "completed")
        self.assertIn("```lean\n", client.messages[2][3]["content"])
        self.assertNotIn('"action": "write_file"', client.messages[2][3]["content"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), lean)

    def test_t1_json_fallback_repairs_compiler_failure_without_json_code_history(self):
        broken = "def handle (input : String) : String := missing\n"
        corrected = "def handle (input : String) : String := input\n"
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content=broken),
            reply("check_candidate"),
            reply("edit_file", path="Candidate.lean",
                  old_text="missing", new_text="input"),
            reply("check_candidate"),
            reply("finish", answer="Checked."),
        )
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        events = []
        with patch("harness.tools.subprocess.Popen") as popen:
            proc = popen.return_value
            proc.communicate.side_effect = [("Candidate.lean:1: error: unknown identifier 'missing'"
                                             + "\nsecondary error" * 300, ""),
                                            ("", "")]
            type(proc).returncode = property(lambda self: 1 if proc.communicate.call_count == 1 else 0)
            result = run_agent(client, tools,
                               "Each turn must be JSON, including writes.",
                               max_steps=5, log=events.append,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True, lean_fence_only=True,
                               lean_json_compat=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual((self.root / "Candidate.lean").read_text(), corrected)
        self.assertIn("```lean\n" + broken, client.messages[1][2]["content"])
        self.assertIn("```lean\n" + corrected, client.messages[3][6]["content"])
        self.assertIn("one handle definition", client.messages[2][-1]["content"])
        self.assertFalse(any(e["action"] == "invalid_model_output" for e in events))
        self.assertEqual(popen.call_count, 2)

    def test_t1_json_fallback_keeps_candidate_safety_rules(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True,
                               writable_outputs={"Candidate.lean"})
        for args in (
            {"path": "Other.lean", "content": "def handle := 1"},
            {"path": "Candidate.lean", "content": "def handle := sorry"},
        ):
            item = decision(reply("write_file", **args), allow_lean=True,
                            lean_fence_only=True, lean_json_compat=True)
            self.assertFalse(tools.execute(item["action"], item["args"])["ok"])
        self.assertFalse((self.root / "Candidate.lean").exists())
        self.assertFalse((self.root / "Other.lean").exists())

    def test_t1_compiler_feedback_is_focused_for_model_but_logged_in_full(self):
        diagnostics = ("Candidate.lean:3:10: error: unknown namespace 'Data.Json'\n"
                       "  declaration context\n"
                       "Candidate.lean:20:4: error: unexpected token 'def'\n"
                       "Candidate.lean:30:2: error: another downstream issue\n")
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := missing\n"),
            reply("finish", answer="Not yet."),
        )
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        events = []
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.returncode = 1
            popen.return_value.communicate.return_value = (diagnostics, "")
            result = run_agent(client, tools, "T1.", max_steps=2,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True,
                               auto_check_candidate=True, log=events.append)
        self.assertEqual(result["status"], "max_steps")
        self.assertEqual(events[0]["observation"]["compile"]["stdout"], diagnostics)
        model_note = client.messages[1][-1]["content"]
        self.assertIn("unknown namespace 'Data.Json'", model_note)
        self.assertIn("declaration context", model_note)
        self.assertIn('"additional_errors": 2', model_note)
        self.assertNotIn("unexpected token 'def'", model_note)
        self.assertIn("react-events.jsonl", model_note)
        summary = model_compile_observation({
            "ok": False, "previous_exit_code": 1, "previous_stdout": diagnostics})
        self.assertIn("unknown namespace", summary["first_error"])
        self.assertNotIn("previous_stdout", summary)
        self.assertIn("checkpoints", TASK_GUIDANCE["T1_vampi_001"])
        self.assertIn("partial draft is NOT a final answer", client.messages[0][0]["content"])

    def test_t1_empty_candidate_rejected_before_write_edit_or_compile(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True,
                               writable_outputs={"Candidate.lean"})
        for content in ("", " \n\t "):
            result = tools.execute("write_file", {"path": "Candidate.lean", "content": content})
            self.assertFalse(result["ok"])
            self.assertIn("empty or whitespace-only", result["error"])
            self.assertFalse((self.root / "Candidate.lean").exists())
        candidate = self.root / "Candidate.lean"
        candidate.write_text("def handle := 1\n")
        result = tools.execute("edit_file", {
            "path": "Candidate.lean", "old_text": "def handle := 1\n", "new_text": ""})
        self.assertFalse(result["ok"])
        self.assertIn("empty or whitespace-only", result["error"])
        self.assertEqual(candidate.read_text(), "def handle := 1\n")
        candidate.write_text("\n")
        with patch("harness.tools.subprocess.Popen") as popen:
            for action, args in (("check_candidate", {}),
                                 ("run_command", {"command": "lake env lean Candidate.lean"})):
                result = tools.execute(action, args)
                self.assertFalse(result["ok"])
                self.assertIn("empty or whitespace-only", result["error"])
            popen.assert_not_called()

    def test_t1_missing_json_arguments_are_actionable(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        for action, args, missing in (
            ("write_file", {"path": "Candidate.lean"}, "content"),
            ("write_file", {"content": "def handle := 1"}, "path"),
            ("edit_file", {"path": "Candidate.lean"}, "old_text, new_text"),
        ):
            result = tools.execute(action, args)
            self.assertFalse(result["ok"])
            self.assertIn(f"{action} requires argument(s): {missing}", result["error"])
            self.assertIn("```lean", result["error"])
            self.assertNotIn(f"'{missing}'", result["error"])

    def test_t1_auto_check_compiles_each_successful_revision_and_returns_errors(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := missing\n"),
            reply("write_file", path="Candidate.lean", content="def handle := 1\n"),
            reply("finish", answer="Checked."),
        )
        compiled = []
        events = []
        with patch("harness.tools.subprocess.Popen") as popen:
            def compile_candidate(*args, **kwargs):
                compiled.append((self.root / "Candidate.lean").read_text())
                proc = Mock()
                proc.returncode = 1 if len(compiled) == 1 else 0
                proc.communicate.return_value = (
                    "Candidate.lean:1: error: unknown identifier 'missing'"
                    if proc.returncode else "", "")
                return proc
            popen.side_effect = compile_candidate
            result = run_agent(client, tools, "T1.", max_steps=3,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True,
                               auto_check_candidate=True, log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(compiled, ["def handle := missing\n", "def handle := 1\n"])
        self.assertEqual(events[0]["observation"]["compile"]["exit_code"], 1)
        self.assertFalse(events[0]["observation"]["ok"])
        self.assertIn("unknown identifier", client.messages[1][-1]["content"])
        self.assertIn("complete revised file", client.messages[1][0]["content"])
        self.assertTrue(events[1]["observation"]["compile"]["ok"])

    def test_t1_auto_check_refusal_is_not_a_successful_check(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: False, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1\n"),
            reply("finish", answer="Checked."),
        )
        with patch("harness.tools.subprocess.Popen") as popen:
            events = []
            result = run_agent(client, tools, "T1.", max_steps=2,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True,
                               auto_check_candidate=True, log=events.append)
            popen.assert_not_called()
        self.assertEqual(result["status"], "max_steps")
        self.assertFalse(events[0]["observation"]["ok"])
        self.assertNotIn("exit_code", events[0]["observation"]["compile"])
        self.assertIn("Run a successful check", events[1]["observation"]["error"])
        self.assertTrue((self.root / "Candidate.lean").exists())

    def test_t1_auto_check_does_not_compile_rejected_or_unchanged_writes(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        code = "def handle := 1\n"
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content=""),
            reply("write_file", path="Candidate.lean", content=code),
            reply("write_file", path="Candidate.lean", content=code),
        )
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.returncode = 0
            popen.return_value.communicate.return_value = ("", "")
            result = run_agent(client, tools, "T1.", max_steps=3,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True,
                               auto_check_candidate=True)
        self.assertEqual(result["status"], "max_steps")
        self.assertEqual(popen.call_count, 1)
        self.assertEqual([s["ok"] for s in result["steps"]], [False, True, False])

    def test_t1_cached_failure_rejects_old_source_without_overwriting_new_draft(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        old = "def handle := missing\n"
        new = "def handle := different\n"
        self.assertTrue(tools.execute("write_file", {
            "path": "Candidate.lean", "content": old})["ok"])
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.returncode = 1
            popen.return_value.communicate.return_value = (
                "Candidate.lean:1: error: unknown identifier 'missing'\n", "")
            self.assertEqual(tools.execute("check_candidate", {})["exit_code"], 1)
            self.assertTrue(tools.execute("write_file", {
                "path": "Candidate.lean", "content": new})["ok"])
            for action, args in (
                ("write_file", {"path": "Candidate.lean", "content": old}),
                ("edit_file", {"path": "Candidate.lean",
                               "old_text": "different", "new_text": "missing"}),
            ):
                result = tools.execute(action, args)
                self.assertFalse(result["ok"])
                self.assertIn("previously failed compilation", result["error"])
                self.assertEqual(result["previous_exit_code"], 1)
                self.assertIn("unknown identifier", result["previous_stdout"])
                self.assertEqual((self.root / "Candidate.lean").read_text(), new)
            popen.assert_called_once()

    def test_t1_cached_failure_stalls_for_correct_reason_then_resets_on_new_compile(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        bad = "def handle := missing\n"
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content=bad),
            reply("write_file", path="Candidate.lean", content=bad),
            reply("write_file", path="Candidate.lean", content=bad),
            reply("write_file", path="Candidate.lean", content="def handle := revised\n"),
            reply("write_file", path="Candidate.lean", content=bad),
            reply("write_file", path="Candidate.lean", content=bad),
            reply("write_file", path="Candidate.lean", content=bad),
        )
        events = []
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.returncode = 1
            popen.return_value.communicate.return_value = ("Candidate.lean:1: error: missing", "")
            result = run_agent(client, tools, "T1.", max_steps=10, log=events.append,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True, auto_check_candidate=True)
        self.assertEqual(result["status"], "stalled")
        self.assertIn("previously failing", result["answer"])
        self.assertNotIn("without an approved compilation", result["answer"])
        self.assertEqual(result["steps"][-1]["step"], 7)
        self.assertEqual(popen.call_count, 2)
        self.assertIn("error: missing", events[-1]["observation"]["previous_stdout"])

    def test_t1_explicit_term_holes_rejected_without_blocking_valid_underscores(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        for code in (
            'def handle (input : String) : String :=\n  let _ : String := "placeholder"\n  _\n',
            "def handle (input : String) : String := _\n",
            'def handle (input : String) : String := "placeholder"\n',
            'def handle (input : String) : String := ""\n',
            'def prior := "a string with \\" escaped quote"\n'
            '/- a block comment of different length -/\n'
            'def handle (input : String) : String := "placeholder"\n',
        ):
            self.assertEqual(len(lean_code_only(code)), len(code))
            self.assertTrue(lean_placeholder_hole(code))
            result = tools.execute("write_file", {
                "path": "Candidate.lean", "content": code})
            self.assertFalse(result["ok"])
            self.assertIn("term hole", result["error"])
            self.assertFalse((self.root / "Candidate.lean").exists())
        valid = ('-- placeholder and _ are harmless here\n'
                 '/- an example of code NOT executed:\n'
                 'def handle (input : String) : String := "placeholder"\n-/\n'
                 'def handle (_input : String) : String :=\n'
                 '  let _ : String := "placeholder _"\n'
                 '  match "x" with\n'
                 '  | _ => "ok"\n')
        self.assertFalse(lean_placeholder_hole(valid))
        self.assertTrue(tools.execute("write_file", {
            "path": "Candidate.lean", "content": valid})["ok"])
        (self.root / "Candidate.lean").write_text("def handle := _\n")
        with patch("harness.tools.subprocess.Popen") as popen:
            result = tools.execute("check_candidate", {})
            self.assertIn("term hole", result["error"])
            popen.assert_not_called()

    def test_t1_fixed_compiler_action_needs_approval_and_uses_argv(self):
        (self.root / "Candidate.lean").write_text("def handle := 1\n")
        tools = WorkspaceTools(self.root, confirm=lambda _: False, candidate_check=True)
        denied = tools.execute("check_candidate", {})
        self.assertFalse(denied["ok"])
        self.assertNotIn("exit_code", denied)
        self.assertFalse(self.tools.execute("check_candidate", {})["ok"])
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("compiled", "")
            popen.return_value.returncode = 0
            tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
            checked = tools.execute("check_candidate", {})
            self.assertTrue(checked["ok"])
            self.assertEqual(popen.call_args.args[0],
                             ["lake", "env", "lean", "Candidate.lean"])
            self.assertFalse(popen.call_args.kwargs["shell"])
            self.assertFalse(tools.execute("check_candidate", {"command": "anything"})["ok"])

    def test_t1_refused_check_does_not_unlock_edits(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: False, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("write_file", path="Candidate.lean", content="def handle := 2"),
            reply("check_candidate"),
            reply("write_file", path="Candidate.lean", content="def handle := 3"),
            reply("run_command", command="which lean"),  # Also refused, not a compile
            reply("write_file", path="Candidate.lean", content="def handle := 4"),
            reply("write_file", path="Candidate.lean", content="def handle := 5"),
        )
        result = run_agent(client, tools, "T1.", max_steps=7,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",),
                           allow_lean_response=True)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 5")

    def test_t1_unchanged_candidate_is_not_recompiled_or_rewritten(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        self.assertTrue(tools.execute("write_file", {
            "path": "Candidate.lean", "content": "def handle := 1\n"})["ok"])
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("compile error", "")
            popen.return_value.returncode = 1
            first = tools.execute("check_candidate", {})
            second = tools.execute("check_candidate", {})
            self.assertEqual(first["exit_code"], 1)
            self.assertNotIn("exit_code", second)
            self.assertEqual(second["previous_exit_code"], 1)
            self.assertIn("compile error", second["previous_stdout"])
            self.assertEqual(popen.call_count, 1)
            no_change = tools.execute("write_file", {
                "path": "Candidate.lean", "content": "def handle := 1\n"})
            self.assertFalse(no_change["ok"])
            self.assertFalse(tools.execute("edit_file", {
                "path": "Candidate.lean", "old_text": "1", "new_text": "1"})["ok"])
            self.assertTrue(tools.execute("edit_file", {
                "path": "Candidate.lean", "old_text": "1", "new_text": "2"})["ok"])
            self.assertIn("exit_code", tools.execute("check_candidate", {}))
            self.assertEqual(popen.call_count, 2)

    def test_t1_repeated_compile_without_edit_stalls(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            *(reply("check_candidate") for _ in range(4)),
        )
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("error", "")
            popen.return_value.returncode = 1
            result = run_agent(client, tools, "T1.", max_steps=8,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True)
            self.assertEqual(popen.call_count, 1)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(result["steps"][-1]["step"], 5)

    def test_t1_legacy_exact_compile_counts_failed_check_and_uses_cache(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("edit_file", path="Candidate.lean", old_text="1", new_text="2"),
            reply("run_command", command="lake env lean Candidate.lean"),
            reply("write_file", path="Candidate.lean", content="def handle := 3"),
            reply("run_command", command="lake env lean Candidate.lean"),
            reply("run_command", command="lake env lean Candidate.lean"),
            reply("finish", answer="Checked"),
        )
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("compiler result", "")
            popen.return_value.returncode = 1
            events = []
            result = run_agent(client, tools, "T1.", max_steps=7,
                               context_limit_chars=2500,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True, log=events.append)
            self.assertEqual(popen.call_count, 2)
            self.assertEqual(popen.call_args.args[0],
                             ["lake", "env", "lean", "Candidate.lean"])
        self.assertEqual(result["status"], "max_steps")
        self.assertTrue(events[3]["observation"]["ok"])
        self.assertNotIn("exit_code", events[5]["observation"])
        self.assertEqual(events[5]["observation"]["previous_exit_code"], 1)

    def test_t1_arbitrary_run_command_does_not_unlock_edits(self):
        tools = WorkspaceTools(self.root,
                               confirm=lambda question: question.startswith("Run host command"),
                               candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("write_file", path="Candidate.lean", content="def handle := 2"),
            reply("run_command", command="true"),
            reply("write_file", path="Candidate.lean", content="def handle := 3"),
        )
        with patch("harness.tools.subprocess.Popen") as popen:
            popen.return_value.communicate.return_value = ("", "")
            popen.return_value.returncode = 0
            result = run_agent(client, tools, "T1.", max_steps=4,
                               context_limit_chars=2500, required_outputs=("Candidate.lean",),
                               allow_lean_response=True)
            self.assertEqual(popen.call_count, 1)  # Only the unrelated command ran.
        self.assertEqual(result["status"], "max_steps")
        self.assertFalse(result["steps"][3]["ok"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 3")

    def test_t1_third_edit_checks_new_file_before_next_repair(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("write_file", path="Candidate.lean", content="def handle := 2"),
            reply("write_file", path="Candidate.lean", content="def handle := 3"),
            reply("write_file", path="Candidate.lean", content="def handle := 4"),
        )
        events = []
        compiled_versions = []
        with patch("harness.tools.subprocess.Popen") as popen:
            def inspect_candidate(*args, **kwargs):
                compiled_versions.append((self.root / "Candidate.lean").read_text())
                process = Mock()
                process.communicate.return_value = ("syntax error", "")
                process.returncode = 1
                return process
            popen.side_effect = inspect_candidate
            result = run_agent(client, tools, "T1.", max_steps=4,
                               context_limit_chars=2500,
                               required_outputs=("Candidate.lean",),
                               allow_lean_response=True, log=events.append)
            self.assertEqual(popen.call_count, 1)
        self.assertEqual(result["status"], "max_steps")
        self.assertEqual(compiled_versions, ["def handle := 3"])
        self.assertFalse(result["steps"][2]["ok"])
        self.assertEqual(events[2]["observation"]["compile"]["exit_code"], 1)
        self.assertEqual(events[2]["observation"]["written"], "Candidate.lean")
        self.assertTrue(result["steps"][3]["ok"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 4")

    def test_t1_auto_check_refusal_does_not_unlock_edits(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: False, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("write_file", path="Candidate.lean", content="def handle := 2"),
            *(reply("write_file", path="Candidate.lean", content=f"def handle := {n}")
              for n in (3, 4, 5)),
        )
        result = run_agent(client, tools, "T1.", max_steps=8,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",),
                           allow_lean_response=True)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 5")

    def test_t1_identical_writes_stop_without_overwriting_candidate(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            *(reply("write_file", path="Candidate.lean", content="def handle := 1")
              for _ in range(3)),
        )
        result = run_agent(client, tools, "T1.", max_steps=30,
                           context_limit_chars=2500, required_outputs=("Candidate.lean",),
                           allow_lean_response=True)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(len(client.messages), 4)
        self.assertIn("identical Candidate.lean", result["answer"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 1")

    def test_t1_forbidden_constructs_are_rejected_before_compilation(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        self.assertIsNone(forbidden_lean_construct(
            '-- sorry\n/- outer /- admit -/ axiom -/\ndef s := "sorry"'))
        for token in ("sorry", "admit", "axiom", "constant"):
            code = (f"def handle : Nat := by {token}\n" if token in ("sorry", "admit")
                    else f"{token} handle : Nat\n")
            self.assertFalse(tools.execute("write_file", {
                "path": "Candidate.lean", "content": code})["ok"])
        self.assertFalse((self.root / "Candidate.lean").exists())
        self.assertTrue(tools.execute("write_file", {
            "path": "Candidate.lean", "content": "def handle : Nat := 1\n"})["ok"])
        self.assertFalse(tools.execute("edit_file", {
            "path": "Candidate.lean", "old_text": ":= 1", "new_text": ":= by sorry"})["ok"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle : Nat := 1\n")
        # Even a file already present before this controller run is gated.
        (self.root / "Candidate.lean").write_text("def handle : Nat := by sorry\n")
        with patch("harness.tools.subprocess.Popen") as popen:
            result = tools.execute("check_candidate", {})
            popen.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertNotIn("exit_code", result)
        self.assertIn("T1 forbids sorry", result["error"])

    def test_t1_repeated_forbidden_submission_stops_without_writing(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True, candidate_check=True)
        client = ScriptedClient(*(reply("write_file", path="Candidate.lean",
                                        content="def handle := by sorry")
                                  for _ in range(4)))
        result = run_agent(client, tools, "T1.", max_steps=10,
                           required_outputs=("Candidate.lean",),
                           allow_lean_response=True)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(len(client.messages), 3)
        self.assertFalse((self.root / "Candidate.lean").exists())

    def test_invalid_json_exhaustion_and_step_limit(self):
        self.assertEqual(run_agent(ScriptedClient("bad", "bad", "bad"), self.tools, "x")["status"],
                          "invalid_decision")
        self.assertEqual(run_agent(ScriptedClient(reply("list_dir", path=".")),
                                    self.tools, "x", max_steps=1)["status"], "max_steps")

    def test_continues_same_workspace_and_history_after_step_block(self):
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="example : True := by trivial\n"),
            reply("run_command", command="test -f Candidate.lean"),
            reply("finish", answer="Checked candidate."),
        )
        result = run_agent(client, self.tools, "Prove.", max_steps=1, max_rounds=3)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["steps"]), 2)
        self.assertIn("Continue this same task", client.messages[1][-1]["content"])
        self.assertIn("Candidate.lean", str(client.messages[2]))
        self.assertTrue((self.root / "Candidate.lean").is_file())

    def test_retries_empty_and_invalid_output_without_repeating_tools(self):
        client = ScriptedClient(
            EmptyContentError("Model returned no content (finish_reason=length)"),
            "bad-json", "still-bad", "not-json", reply("finish", answer="Done."),
        )
        original = client.complete

        def complete(messages):
            answer = original(messages)
            if isinstance(answer, Exception):
                raise answer
            return answer

        client.complete = complete
        result = run_agent(client, self.tools, "Prove.", max_steps=1, max_model_retries=2)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["steps"], [])
        self.assertEqual(len(client.messages), 5)
        self.assertIn("one short JSON action", client.messages[1][-1]["content"])

    def test_retry_budget_and_round_limits_stop(self):
        client = ScriptedClient(*("invalid" for _ in range(4)))
        self.assertEqual(run_agent(client, self.tools, "Prove.",
                                   max_model_retries=1)["status"], "invalid_decision")
        self.assertEqual(len(client.messages), 4)
        client = ScriptedClient(*(EmptyContentError("empty") for _ in range(3)))
        def empty_complete(messages):
            client.messages.append([item.copy() for item in messages])
            raise next(client.replies)
        client.complete = empty_complete
        self.assertEqual(run_agent(client, self.tools, "Prove.")["status"], "empty_response")
        self.assertEqual(len(client.messages), 3)
        client = ScriptedClient(*(reply("list_dir", path=".") for _ in range(2)))
        self.assertEqual(run_agent(client, self.tools, "Prove.", max_steps=1,
                                   max_rounds=2)["status"], "max_steps")
        self.assertEqual(len(client.messages), 2)

    def test_compact_observations_keep_latest_and_workspace_state(self):
        (self.root / "long.txt").write_text("A" * 2000)
        client = ScriptedClient(
            reply("read_file", path="long.txt"),
            reply("write_file", path="Candidate.lean", content="example : True := by trivial\n"),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Checked."),
        )
        result = run_agent(client, self.tools, "Submit.", max_steps=4,
                           observation_limit=500, required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "completed")
        self.assertLessEqual(len(client.messages[1][-1]["content"]), 600)
        self.assertLessEqual(len(client.messages[2][2]["content"]), 180)
        self.assertTrue((self.root / "Candidate.lean").is_file())

    def test_repeated_identical_read_stops_instead_of_consuming_steps(self):
        client = ScriptedClient(*(reply("read_file", path="/workspace/task.json")
                                  for _ in range(3)))
        events = []
        result = run_agent(client, self.tools, "Submit.", max_steps=40, log=events.append)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(len(client.messages), 3)
        self.assertIn('use "task.json"', events[0]["observation"]["error"])
        self.assertIn("Repeated identical", events[-1]["observation"]["error"])

    def test_t1_compacts_actions_but_preserves_public_source(self):
        (self.root / "handler.py").write_text("def update_email():\n    return 204\n")
        client = ScriptedClient(
            reply("read_file", path="handler.py"),
            reply("write_file", path="Candidate.lean", content="-- code " + "x" * 2800),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Submitted."),
        )
        result = run_agent(client, self.tools, "T1.", max_steps=4,
                           context_limit_chars=2000, required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "completed")
        context = json.dumps(client.messages[-1])
        self.assertIn("return 204", context)
        self.assertIn("Candidate.lean exists", context)
        self.assertIn("Current Candidate.lean", context)

    def test_t1_inline_sources_only_from_exported_workspace(self):
        (self.root / "handler.py").write_text("def update_email(): return 204\n")
        (self.root / "spec.yaml").write_text("openapi: 3.0.1\n")
        (self.root / "reference.lean").write_text("PRIVATE ANSWER")
        task = {"inputs": {"source_code": "handler.py", "openapi_spec": "spec.yaml",
                           "reference": "reference.lean"}}
        sources = public_t1_sources(self.root, task)
        self.assertIn("return 204", sources)
        self.assertIn("openapi: 3.0.1", sources)
        self.assertNotIn("PRIVATE ANSWER", sources)
        task["inputs"]["source_code"] = "../reference.lean"
        with self.assertRaises(ValueError):
            public_t1_sources(self.root, task)

    def test_qwen_runtime_uses_observed_16k_and_thinking_by_default(self):
        settings = Settings(Endpoint("qwen3.5-9b", "http://127.0.0.1/v1",
                                     context_window=32768),
                            Budget(max_output_tokens=16384))
        client = ChatClient("http://127.0.0.1/v1", "qwen3.5-9b", "dummy",
                            max_tokens=16384)
        runtime = configure_qwen_runtime(client, settings, "qwen3.5-9b",
                                         "T1_formalization", None)
        self.assertEqual(runtime.endpoint.context_window, 16384)
        self.assertEqual(client.max_tokens, 8192)
        self.assertEqual(client.reasoning_effort, "medium")
        client.reasoning_effort = "none"
        runtime = configure_qwen_runtime(client, settings, "qwen3.5-9b",
                                         "T1_formalization", "none")
        self.assertEqual(client.reasoning_effort, "none")
        self.assertIs(configure_qwen_runtime(client, settings, "other-model",
                                             "T1_formalization", None), settings)
        qwen4 = ChatClient("http://127.0.0.1/v1", "qwen4-35b-a3b", "dummy",
                           max_tokens=16384, reasoning_effort="off")
        self.assertIs(configure_qwen_runtime(qwen4, settings, "qwen4-35b-a3b",
                                             "T1_formalization", "off"), settings)
        self.assertEqual(qwen4.max_tokens, 16384)
        self.assertEqual(qwen4.reasoning_effort, "off")
        qwen4.reasoning_effort = "none"
        with self.assertRaisesRegex(ValueError, "reasoning_effort off/low/high/xhigh"):
            configure_qwen_runtime(qwen4, settings, "qwen4-35b-a3b",
                                   "T1_formalization", "none")

    def test_t1_compaction_preserves_inline_source_and_current_candidate(self):
        request = "source_code (handler.py):\nAUTH_BEFORE_UPDATE\nopenapi_spec (spec.yaml):\n204"
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 123\n" + "x" * 2100),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Checked."),
        )
        result = run_agent(client, self.tools, request, max_steps=3,
                           context_limit_chars=2000, required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "completed")
        context = json.dumps(client.messages[-1])
        self.assertIn("AUTH_BEFORE_UPDATE", context)
        self.assertIn("def handle := 123", context)
        self.assertIn("compile it with lake env lean", context)

    def test_t1_read_observation_is_not_truncated_before_model_sees_it(self):
        (self.root / "Candidate.lean").write_text("def handle := " + "x" * 2500)
        client = ScriptedClient(reply("read_file", path="./Candidate.lean"),
                                reply("finish", answer="Read."))
        result = run_agent(client, self.tools, "T1.", max_steps=2,
                           context_limit_chars=10000, observation_limit=1800,
                           required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "completed")
        self.assertIn("x" * 2000, client.messages[1][-1]["content"])
        self.assertNotIn("characters omitted", client.messages[1][-1]["content"])

    def test_t1_warns_on_nonconsecutive_reread_then_allows_submission(self):
        client = ScriptedClient(
            reply("read_file", path="task.json"),
            reply("list_dir", path="."),
            reply("read_file", path="task.json"),
            reply("list_dir", path="."),
            reply("read_file", path="task.json"),
            reply("write_file", path="Candidate.lean", content="def handle := 1"),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Submitted."),
        )
        events = []
        result = run_agent(client, self.tools, "T1.", max_steps=10,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",), log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][4]["ok"])
        self.assertIn("task.json: lines 1-1",
                      events[4]["observation"]["read_summary"])
        self.assertIn("Write Candidate.lean", client.messages[5][-1]["content"])

    def test_t1_stops_after_two_read_warnings(self):
        client = ScriptedClient(*(reply("read_file", path="task.json")
                                  for _ in range(5)))
        result = run_agent(client, self.tools, "T1.", max_steps=10,
                           context_limit_chars=2500)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(result["steps"][-1]["step"], 5)
        self.assertEqual([step["ok"] for step in result["steps"]],
                         [True, True, False, False, False])

    def test_t1_allows_inspecting_candidate_after_input_warnings(self):
        client = ScriptedClient(
            reply("read_file", path="task.json"),
            reply("read_file", path="task.json"),
            reply("read_file", path="task.json"),  # Warn, don't reopen input
            reply("write_file", path="Candidate.lean", content="def handle := 1\n"),
            reply("read_file", path="Candidate.lean"),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Checked."),
        )
        events = []
        result = run_agent(client, self.tools, "T1.", max_steps=8,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",), log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][2]["ok"])
        self.assertTrue(result["steps"][4]["ok"])
        self.assertIn("def handle := 1", events[4]["observation"]["content"])

    def test_t1_writing_does_not_reset_input_reread_warnings(self):
        client = ScriptedClient(
            reply("read_file", path="task.json"),
            reply("read_file", path="task.json"),
            reply("read_file", path="task.json"),  # Warn once
            reply("write_file", path="Candidate.lean", content="def handle := 1\n"),
            reply("read_file", path="task.json"),  # Warn twice
            reply("write_file", path="Candidate.lean", content="def handle := 2\n"),
            reply("read_file", path="task.json"),  # Stalled despite second write
        )
        events = []
        result = run_agent(client, self.tools, "T1.", max_steps=8,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",), log=events.append)
        self.assertEqual(result["status"], "stalled")
        self.assertFalse(result["steps"][4]["ok"])
        self.assertIn("Run lake env lean Candidate.lean",
                      events[4]["observation"]["next_action"])
        self.assertEqual(result["steps"][-1]["step"], 7)

    def test_t1_repeated_writes_must_attempt_check_then_can_repair(self):
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="def handle := 1\n"),
            reply("write_file", path="Candidate.lean", content="def handle := 2\n"),
            reply("write_file", path="Candidate.lean", content="def handle := 3\n"),
            reply("run_command", command="false"),  # Failed compile permits repair
            reply("write_file", path="Candidate.lean", content="def handle := 4\n"),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Checked."),
        )
        events = []
        result = run_agent(client, self.tools, "T1.", max_steps=8,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",), log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][2]["ok"])
        self.assertIn("Run lake env lean Candidate.lean", events[2]["observation"]["error"])
        self.assertEqual((self.root / "Candidate.lean").read_text(), "def handle := 4\n")

    def test_t1_write_read_oscillation_stops_even_when_source_reads_vary(self):
        replies = []
        for n in range(5):
            replies.extend((reply("write_file", path="Candidate.lean",
                                  content=f"def handle := {n}\n"),
                            reply("read_file", path="task.json",
                                  start_line=n + 1)))
        client = ScriptedClient(*replies)
        result = run_agent(client, self.tools, "T1.", max_steps=12,
                           context_limit_chars=2500,
                           required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "stalled")
        self.assertLess(len(result["steps"]), 10)
        self.assertIn("without an approved compilation", result["answer"])

    def test_length_at_effective_context_limit_stops_without_repair_spam(self):
        client = ScriptedClient('{"thought":"truncated"')
        client.last_completion = {"finish_reason": "length",
                                  "prompt_tokens": 4063, "completion_tokens": 33}
        result = run_agent(client, self.tools, "T1.", max_model_retries=2)
        self.assertEqual(result["status"], "context_exhausted")
        self.assertEqual(len(client.messages), 1)
        self.assertIn("upstream", result["answer"].lower())

    def test_t1_read_pagination_has_contiguous_lines_and_next_line(self):
        (self.root / "large.txt").write_text("\n".join(f"item {n}" for n in range(50)))
        tools = WorkspaceTools(self.root, confirm=lambda _: True, read_char_limit=55)
        first = tools.execute("read_file", {"path": "large.txt"})
        self.assertEqual(first["content"], "\n".join(f"{n}: item {n - 1}" for n in range(1, 6)))
        self.assertEqual(first["next_line"], 6)
        second = tools.execute("read_file", {"path": "large.txt", "start_line": first["next_line"]})
        self.assertTrue(second["content"].startswith("6: item 5"))
        self.assertEqual(second["total_lines"], 50)

    def test_t1_rejects_wrong_output_path_and_string_line_numbers(self):
        tools = WorkspaceTools(self.root, confirm=lambda _: True,
                               writable_outputs={"Candidate.lean"}, read_char_limit=850)
        wrong = tools.execute("write_file", {"path": "data/handle_lean.py", "content": "pass"})
        self.assertFalse(wrong["ok"])
        self.assertIn("Candidate.lean", wrong["error"])
        self.assertFalse((self.root / "data/handle_lean.py").exists())
        malformed = tools.execute("read_file", {"path": "task.json", "start_line": "23"})
        self.assertFalse(malformed["ok"])
        self.assertIn("positive integer", malformed["error"])
        self.assertTrue(tools.execute(
            "write_file", {"path": "Candidate.lean", "content": "def handle := 1"})["ok"])

    def test_shell_uses_preinstalled_elan_without_exposing_host_home(self):
        (self.root / "lean-toolchain").write_text("leanprover/lean4:v4.15.0\n")
        result = self.tools.execute(
            "run_command", {"command": 'printf "%s\\n%s\\n%s" "$HOME" "$ELAN_HOME" "$ELAN_TOOLCHAIN"'})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stdout"].splitlines(),
                          [str(self.root), os.environ.get("ELAN_HOME", str(Path.home() / ".elan")),
                           "leanprover/lean4:v4.15.0"])

    def test_shell_finds_elan_bin_when_caller_path_omits_it(self):
        with patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            result = self.tools.execute("run_command", {"command": 'printf "%s" "$PATH"'})
        self.assertTrue(result["ok"], result)
        elan_home = os.environ.get("ELAN_HOME", str(Path.home() / ".elan"))
        self.assertTrue(result["stdout"].startswith(str(Path(elan_home) / "bin")
                                                         + os.pathsep), result["stdout"])

    def test_provider_error_preserves_completed_steps_without_retry(self):
        client = ScriptedClient(reply("list_dir", path="."))
        calls = 0

        def complete(messages):
            nonlocal calls
            calls += 1
            client.messages.append([item.copy() for item in messages])
            if calls == 1:
                return reply("list_dir", path=".")
            raise RuntimeError("HTTP 401: authentication required")

        client.complete = complete
        result = run_agent(client, self.tools, "Prove.", max_model_retries=2)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["steps"]), 1)
        self.assertEqual(calls, 2)

    def test_transient_upstream_retries_same_step_without_repeating_tool(self):
        client = ScriptedClient()
        replies = iter([TransientModelError("HTTP 502: upstream dial tcp i/o timeout"),
                        reply("write_file", path="Candidate.lean",
                              content="example : True := by trivial\n"),
                        reply("run_command", command="test -s Candidate.lean"),
                        reply("finish", answer="Done")])

        def complete(messages):
            client.messages.append([item.copy() for item in messages])
            value = next(replies)
            if isinstance(value, Exception):
                raise value
            return value

        client.complete = complete
        events = []
        with patch("harness.agent_loop.time.sleep") as sleep:
            result = run_agent(client, self.tools, "Submit.", max_steps=3,
                               max_transport_retries=2, required_outputs=("Candidate.lean",),
                               log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["steps"]), 2)
        self.assertEqual(client.messages[0], client.messages[1])
        self.assertEqual([event["action"] for event in events],
                         ["model_retry", "write_file", "run_command", "finish"])
        # subprocess.communicate may also sleep while polling; only the
        # controller's first backoff call is relevant here.
        self.assertEqual(sleep.call_args_list[0].args, (1,))

    def test_transient_retries_exhaust_and_do_not_retry_auth_errors(self):
        client = ScriptedClient()
        calls = 0

        def complete(messages):
            nonlocal calls
            calls += 1
            raise TransientModelError("HTTP 502: upstream timeout")

        client.complete = complete
        with patch("harness.agent_loop.time.sleep") as sleep:
            result = run_agent(client, self.tools, "Submit.", max_transport_retries=2)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(calls, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(result["steps"], [])

        def unauthorized(messages):
            nonlocal calls
            calls += 1
            raise RuntimeError("HTTP 401: invalid key")

        client.complete = unauthorized
        result = run_agent(client, self.tools, "Submit.", max_transport_retries=2)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(calls, 4)

    def test_finish_requires_checked_submission_when_requested(self):
        client = ScriptedClient(
            reply("finish", answer="Explained the task without writing a submission."),
            reply("write_file", path="Candidate.lean", content="example : True := by trivial\n"),
            reply("finish", answer="Written."),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Checked."),
        )
        result = run_agent(client, self.tools, "Submit.", max_steps=5,
                           required_outputs=("Candidate.lean",))
        self.assertEqual(result["status"], "completed")
        self.assertEqual([step["ok"] for step in result["steps"]], [False, True, False, True])
        self.assertIn("Cannot finish", client.messages[1][-1]["content"])
        self.assertIn("successful check", client.messages[3][-1]["content"])

    def test_finish_requires_all_task_outputs(self):
        (self.root / "Candidate.lean").write_text("example : True := by trivial\n")
        client = ScriptedClient(reply("finish", answer="Done"))
        events = []
        result = run_agent(client, self.tools, "Submit.", max_steps=1,
                           required_outputs=("Candidate.lean", "Counterexample.json"),
                           log=events.append)
        self.assertEqual(result["status"], "max_steps")
        self.assertIn("Counterexample.json", events[0]["observation"]["error"])
        self.assertFalse(result["steps"][0]["ok"])

    def test_public_finish_check_rejects_stub_then_accepts_repair(self):
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content='def handle (_ : String) : String := "{}"\n'),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Stub."),
            reply("edit_file", path="Candidate.lean",
                  old_text='"{}"', new_text='"fixed"'),
            reply("run_command", command="test -s Candidate.lean"),
            reply("finish", answer="Repaired."),
        )
        checks = []
        events = []

        def public_check(remaining):
            checks.append((self.root / "Candidate.lean").read_text())
            return (len(checks) == 2,
                    "Public T1 smoke: status/body or persistent users mismatch.")

        result = run_agent(client, self.tools, "Submit.", max_steps=6,
                           required_outputs=("Candidate.lean",), finish_check=public_check,
                           log=events.append)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(checks), 2)
        self.assertIn("Public T1 smoke", events[2]["observation"]["error"])
        self.assertEqual([event["action"] for event in events],
                         ["write_file", "run_command", "finish", "edit_file", "run_command", "finish"])
        self.assertFalse(events[2]["observation"]["ok"])
        self.assertEqual(result["steps"][2]["ok"], False)
        self.assertEqual(execution_status(result["status"]), "submitted")
        self.assertEqual(execution_status("failed"), "failed")

    def test_preexisting_candidate_is_still_publicly_checked_at_finish(self):
        (self.root / "Candidate.lean").write_text('def handle (_ : String) : String := "{}"\n')
        client = ScriptedClient(reply("finish", answer="Done."))
        checks = []
        result = run_agent(client, self.tools, "Submit.", max_steps=1,
                           required_outputs=("Candidate.lean",),
                           finish_check=lambda remaining: (checks.append(remaining) or True, "ok"))
        # A pre-existing submission is still subject to a public check.
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(checks), 1)

    def test_path_traversal_symlink_and_protected_input(self):
        outside = self.root.parent / "outside"
        (self.root / "link").symlink_to(outside)
        for path in ("../outside", "/etc/passwd", "link/file"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                workspace_path(self.root, path)
        self.assertFalse(self.tools.execute("write_file", {"path": "task.json", "content": "changed"})["ok"])
        self.assertEqual((self.root / "task.json").read_text(), '{"task":"proof"}')

    def test_dangerous_command_asks_even_without_confirm_all(self):
        tools = WorkspaceTools(self.root, confirm=lambda question: False, confirm_all=False)
        for command in ("rm -rf .", "sudo echo hello", "cat task.json > /tmp/leak"):
            with self.subTest(command=command):
                result = tools.execute("run_command", {"command": command})
                self.assertFalse(result["ok"])
                self.assertIn("declined", result["error"])

    def test_no_terminal_confirmation_denies_commands(self):
        tools = WorkspaceTools(self.root, confirm=lambda question: False)
        result = tools.execute("run_command", {"command": "pwd"})
        self.assertFalse(result["ok"])
        self.assertNotIn("stdout", result)

    def test_command_timeout(self):
        tools = WorkspaceTools(self.root, confirm=lambda question: True,
                               command_timeout=0.1)
        result = tools.execute("run_command", {"command": "sleep 2"})
        self.assertEqual(result["exit_code"], 124)
        self.assertIn("timed out", result["stderr"])

    def test_edit_requires_unique_match_and_check_after_edit(self):
        client = ScriptedClient(
            reply("write_file", path="Candidate.lean", content="example : True := by trivial\n"),
            reply("finish", answer="Done"),
            reply("run_command", command="test -f Candidate.lean"),
            reply("finish", answer="Đã tạo file và kiểm tra."),
        )
        result = run_agent(client, self.tools, "Viết code.")
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][1]["ok"])
        self.assertEqual(self.tools.execute("edit_file", {"path": "Candidate.lean",
                           "old_text": "missing", "new_text": "x"})["ok"], False)

    def test_output_clip_preserves_head_and_tail(self):
        text = "a" * 1000 + "b" * 1000
        shortened = clip(text, 100)
        self.assertLess(len(shortened), len(text))
        self.assertTrue(shortened.startswith("aaaa"))
        self.assertTrue(shortened.endswith("bbbb"))


if __name__ == "__main__":
    unittest.main()
