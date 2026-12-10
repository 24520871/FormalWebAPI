"""SDK ReAct, evaluator feedback and sbx routing. No external LLM calls."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from harness.agent_loop import run_agent
from harness.evaluate import execute
from harness.interfaces import Endpoint, Settings
from harness.runner import prepare
from harness.sandbox_executor import SandboxEvaluator, SandboxTools, SandboxTransport
from harness.sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock
from harness.skills import NoSkills
from harness.tasks import ROOT
from harness.tests.test_react import ScriptedClient, reply
from harness.verification import configure_runtime


class VerificationTests(unittest.TestCase):
    def test_all_tasks_use_same_sdk_controller_and_task_specific_outputs(self):
        from harness.verification import main
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            config.write_text("endpoint:\n  base_url: http://localhost:8000/v1\n"
                              "  model: fixture\n  api_key_env: VERIFY_TEST_KEY\n")
            args = SimpleNamespace(max_steps=5, max_rounds=1, max_continuations=2,
                                   check_timeout=30, skill_mode="none", skill=[], config=config,
                                   output_dir=str(Path(directory) / "runs"), all_tasks=True,
                                   runtime_lock=ROOT / "sandbox/runtime-lock.json", cpus=2,
                                   memory_mib=2048, workspace_mib=256, tmp_mib=64, pids=128)
            def execute(prepared, settings):
                from harness.runner import write_json
                write_json(prepared.directory / "independent-evaluation.json",
                           {"status": "needs_review", "solved": None})
                return {"status": "completed"}
            with patch.dict(os.environ, {"VERIFY_TEST_KEY": "fake-key"}), \
                 patch("harness.verification.DisposableSandboxes") as managed, \
                 patch("harness.verification.DeepSeekRunner.run", side_effect=execute), \
                 patch("builtins.print"):
                managed.return_value.__enter__.return_value.names = {"agent": "test-agent", "eval": "test-eval"}
                managed.return_value.__enter__.return_value.state = {"sandboxes": {}}
                self.assertEqual(main(args), 0)
            manifests = [json.loads(p.read_text()) for p in (Path(directory) / "runs").glob("*/manifest.json")]
            self.assertEqual(len(manifests), 5)
            for manifest in manifests:
                opts = manifest["controller"]
                self.assertEqual(opts["name"], "react-sdk-native")
                self.assertFalse(opts["host_model_tools"])
                expected = {"Candidate.lean"}
                if manifest["task_type"] == "T4_patch_generation":
                    expected.add("Counterexample.json")
                if manifest["task_type"] == "T5_api_evolution":
                    expected.add("UpdatedOpenAPI.yaml")
                self.assertEqual(set(opts["required_outputs"]), expected)

    def test_rejected_finish_feeds_back_and_needs_review_is_not_solved(self):
        with tempfile.TemporaryDirectory() as directory:
            from harness.tools import WorkspaceTools
            root = Path(directory)
            (root / "Candidate.lean").write_text("candidate")
            tools = WorkspaceTools(root, confirm=lambda _: True)
            client = ScriptedClient(reply("finish", answer="First"),
                                    reply("write_file", path="Candidate.lean", content="repaired"),
                                    reply("run_command", command="test -s Candidate.lean"),
                                    reply("finish", answer="Repaired"))
            check = Mock(side_effect=[{"status": "rejected", "solved": False,
                                       "checks": [{"detail": "incorrect statement"}]},
                                      {"status": "needs_review", "solved": None}])
            result = run_agent(client, tools, "T2", max_steps=4,
                               required_outputs=("Candidate.lean",), finish_check=check)
            self.assertEqual(result["status"], "completed")
            self.assertIsNone(result["evaluation"]["solved"])
            self.assertEqual(check.call_count, 2)
            self.assertIn("incorrect statement", str(client.messages[1]))

    def test_infrastructure_error_stops_repairs(self):
        with tempfile.TemporaryDirectory() as directory:
            from harness.tools import WorkspaceTools
            result = run_agent(ScriptedClient(reply("finish", answer="Done")),
                               WorkspaceTools(Path(directory), confirm=lambda _: True), "task",
                               finish_check=lambda: {"status": "infrastructure_error", "solved": None})
            self.assertEqual(result["status"], "infrastructure_error")

    def test_snapshot_cannot_write_outside_host_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "task.json").write_text("unchanged")
            transport = Mock()
            transport.call.return_value = {"ok": True}
            tools = SandboxTools(root, transport, protected={"task.json"})
            transport.call.return_value = {"ok": True, "files": {"../escape": "aGk="}}
            with self.assertRaises(ValueError):
                tools.sync()
            self.assertEqual((root / "task.json").read_text(), "unchanged")

    def test_remote_tool_command_is_not_run_by_host_shell(self):
        transport = SandboxTransport("formalwebapi")
        with patch("harness.sandbox_executor.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr="")
            transport.call("/home/agent/formalwebapi-runs/test", "run_command", {"command": "echo test; pwd"})
            argv = run.call_args.args[0]
            self.assertEqual(argv[:9], ["sbx", "--no-input", "exec", "-i", "formalwebapi", "sudo", "-n", "/usr/bin/python3", "-I"])
            self.assertNotIn("shell", run.call_args.kwargs)
            self.assertNotIn("echo test; pwd", argv)
            self.assertIn("echo test; pwd", run.call_args.kwargs["input"])

    def test_preflight_refuses_host_mounts(self):
        with patch("harness.sandbox_executor.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps({"host_mounts": ["/repo"]}), stderr="")
            with self.assertRaisesRegex(ValueError, "without host mounts"):
                SandboxTransport("test").preflight()


# Reuse the same real T1–T5 accept/reject cases through the sandbox executor.
# Reference fragments remain test fixtures; no reference proofs are exported as task inputs.
from harness.tests import test_evaluate


class SandboxEvaluationIntegrationTests(test_evaluate.EvaluationTests):
    __unittest_skip__ = os.environ.get("RUN_SBX_INTEGRATION") != "1"
    __unittest_skip_why__ = "Opt-in sbx evaluation tests; no model calls"

    @classmethod
    def setUpClass(cls):
        import uuid
        cls.lifecycle_temp = tempfile.TemporaryDirectory()
        directory = Path(cls.lifecycle_temp.name) / ("run-" + uuid.uuid4().hex)
        directory.mkdir()
        cls.managed = DisposableSandboxes(directory, lock=runtime_lock(), limits=SandboxLimits())
        try:
            cls.managed.__enter__()
        except BaseException:
            cls.lifecycle_temp.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        try:
            errors = cls.managed.close()
            if errors:
                raise RuntimeError(errors)
        finally:
            cls.lifecycle_temp.cleanup()

    def setUp(self):
        super().setUp()
        transport = SandboxTransport(self.managed.names["eval"])
        transport.preflight()
        executor = SandboxEvaluator(transport)
        evaluate = test_evaluate.evaluate_run
        patcher = patch.object(test_evaluate, "evaluate_run",
                               side_effect=lambda *a, **kw: evaluate(*a, executor=executor, **kw))
        patcher.start()
        self.addCleanup(patcher.stop)


@unittest.skipUnless(os.environ.get("RUN_DSH_INTEGRATION") == "1" and
                     os.environ.get("RUN_SBX_INTEGRATION") == "1", "Opt-in full SDK + sbx CLI test")
class VerificationCLIIntegrationTests(unittest.TestCase):
    def test_wrong_statement_repaired_in_same_sdk_session_and_verified_in_sandbox(self):
        import subprocess
        import sys
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        # Trusted fixture for testing the transport/evaluator, never a model result or benchmark score.
        proof = (test_evaluate.BENCH / "formal_ground_truth/VampiFormal/Properties/Proofs.lean").read_text().splitlines()
        imports = "import VampiFormal.Properties.Invariants\nimport VampiFormal.V2_Patched.Users\n"
        good = imports + "namespace VampiFormal.Properties\nopen Common\n" + "\n".join(proof[7:16]) + "\nend VampiFormal.Properties\n"
        bad = imports + "theorem VampiFormal.Properties.patchedPasswordOwnerOnly : True := by trivial\n"
        check = ("python3 -c 'import os; assert not os.environ.get(\"VERIFY_TEST_KEY\")'"
                 " && lake build && lake env lean Candidate.lean")
        decisions = [("list_dir", {"path": "."}), ("read_file", {"path": "task.json"}),
                     ("write_file", {"path": "Candidate.lean", "content": bad}),
                     ("run_command", {"command": check}), ("submit", {}),
                     ("write_file", {"path": "Candidate.lean", "content": good}),
                     ("run_command", {"command": check}), ("submit", {})]
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append(body)
                index = len(received)-1
                if index < len(decisions):
                    name, args = decisions[index]
                    delta = {"role": "assistant", "content": "Checking the fixture with native tools.",
                             "reasoning_content": "Inspect real files and repair the rejected proof.",
                             "tool_calls": [{"index": 0, "id": f"fixture-call-{index}", "type": "function",
                                             "function": {"name": name, "arguments": json.dumps(args)}}]}
                    finish_reason = "tool_calls"
                else:
                    delta = {"role": "assistant", "content": "The native submission has been accepted."}
                    finish_reason = "stop"
                packet = {"id": "fixture", "object": "chat.completion.chunk", "created": 1,
                          "model": body["model"], "choices": [{"index": 0, "delta": {
                              **delta}, "finish_reason": None}]}
                end = {**packet, "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}],
                       "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}
                data = ("data: " + json.dumps(packet) + "\n\ndata: " + json.dumps(end)
                        + "\n\ndata: [DONE]\n\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                config = root / "config.yaml"
                config.write_text(f"endpoint:\n  model: fixture\n  base_url: http://127.0.0.1:{server.server_port}/v1\n"
                                  "  api_key_env: VERIFY_TEST_KEY\nbudget:\n  wall_seconds: 240\n  max_output_tokens: 4096\n")
                task = next((ROOT / "benchmarks/vampi/benchmark_tasks").glob("T3*/*.json"))
                proc = subprocess.run([sys.executable, "-m", "harness", "verify", "--task", str(task),
                                       "--config", str(config),
                                       "--output-dir", str(root / "runs"), "--max-steps", "12", "--max-rounds", "1"],
                                      env=dict(os.environ, VERIFY_TEST_KEY="fixture-secret"), cwd=ROOT,
                                      capture_output=True, text=True, timeout=270)
                run = next((root / "runs").glob("run-*"))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr + (run / "worker.log").read_text())
                history = [json.loads(line) for line in (run / "evaluation-history.jsonl").read_text().splitlines()]
                self.assertEqual([r["status"] for r in history], ["rejected", "verified"])
                self.assertTrue(all(r["execution"]["backend"] == "sbx" for r in history))
                self.assertGreaterEqual(len(received), len(decisions))
                self.assertLessEqual(len(received), len(decisions)+1)
                from harness.native_bridge import TOOL_SCHEMAS
                self.assertTrue(all({t['function']['name'] for t in r.get('tools', [])} == set(TOOL_SCHEMAS) for r in received))
                self.assertIn('rejected', json.dumps(received[5]["messages"]))
                self.assertNotIn("fixture-secret", proc.stdout + proc.stderr)
                self.assertFalse((run / "workspace/.lake").exists(), "Lean must not build on the host")
                lifecycle = json.loads((run / "sandbox-lifecycle.json").read_text())
                self.assertTrue(lifecycle["cleanup_complete"])
                self.assertEqual({s["state"] for s in lifecycle["sandboxes"].values()}, {"removed"})
                self.assertTrue(all(r["execution"]["separate_sandbox"] for r in history))
                progress = [json.loads(line) for line in (run / "progress.jsonl").read_text().splitlines()]
                kinds = [e["kind"] for e in progress]
                writes = [e['observation'] for e in progress
                          if e['kind'] == 'action_result' and e['action'] == 'write_file']
                self.assertEqual(len(writes), 2)
                self.assertTrue(all(r['ok'] for r in writes), writes)
                self.assertEqual(kinds[0], "task_start")
                self.assertEqual(kinds[-1], "task_end")
                self.assertLess(kinds.index("action_start"), kinds.index("action_result"))
                self.assertIn("reasoning", kinds)
                self.assertIn("token_usage", kinds)
                self.assertIn("evaluator_command_start", kinds)
                self.assertEqual([e["status"] for e in progress if e["kind"] == "evaluation_result"], ["rejected", "verified"])
                self.assertNotIn("fixture-secret", (run / "progress.jsonl").read_text())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
