"""Offline tests: no SDK, network, model credentials, or trusted proofs."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness.agent_loop import decision, run_agent
from harness.llm_client import EmptyContentError, TransientModelError
from harness.react import execution_status
from harness.safety import workspace_path
from harness.tools import WorkspaceTools, clip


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
        self.assertNotIn("not json", json.dumps(invalid))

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
        self.assertNotIn("x" * 200, context)

    def test_t1_stops_nonconsecutive_rereads(self):
        client = ScriptedClient(
            reply("read_file", path="task.json"),
            reply("list_dir", path="."),
            reply("read_file", path="task.json"),
            reply("list_dir", path="."),
            reply("read_file", path="task.json"),
        )
        result = run_agent(client, self.tools, "T1.", max_steps=10,
                           context_limit_chars=2500)
        self.assertEqual(result["status"], "stalled")
        self.assertEqual(result["steps"][-1]["step"], 5)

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
        sleep.assert_called_once_with(1)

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
