"""Offline tests: no SDK, network, model credentials, or trusted proofs."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harness.agent_loop import decision, run_agent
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
        result = run_agent(client, self.tools, "Kiểm tra.")
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("Invalid decision JSON", client.messages[1][-1]["content"])
        self.assertIn("missing.lean", client.messages[2][-1]["content"])

    def test_invalid_json_exhaustion_and_step_limit(self):
        self.assertEqual(run_agent(ScriptedClient("bad", "bad", "bad"), self.tools, "x")["status"],
                         "invalid_decision")
        self.assertEqual(run_agent(ScriptedClient(reply("list_dir", path=".")),
                                   self.tools, "x", max_steps=1)["status"], "max_steps")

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
