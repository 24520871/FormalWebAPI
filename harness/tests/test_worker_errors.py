"""Provider errors must reach summaries with credentials redacted."""
import json
import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from harness.interfaces import Endpoint, Settings
from harness.rq1 import TASK
from harness.runner import prepare, write_json
from harness.skills import NoSkills
from harness.worker import main


class WorkerErrorTests(unittest.TestCase):
    def check_failure(self, rq1, error):
        key = "fixture-private-key"
        with tempfile.TemporaryDirectory() as directory:
            run = prepare(TASK, Settings(Endpoint("test", "http://localhost:8000/v1"),
                                         output_dir=directory), NoSkills())
            if rq1:
                run.manifest["rq1"] = {"max_repairs": 2}
                write_json(run.directory / "manifest.json", run.manifest)
            runtime = MagicMock()
            target = runtime.start_session.return_value if rq1 else runtime

            def execute(*args, on_notification, **kwargs):
                payload = {"event": {"type": "turn/end", "data": {"reason": {
                    "kind": "error", "error": error}}}}
                if error:
                    on_notification(SimpleNamespace(method="session.event", payload=payload))
                return SimpleNamespace(finish_reason="error", final_response="", events=[])

            target.run.side_effect = execute
            sdk = MagicMock()
            sdk.return_value.__enter__.return_value = runtime
            with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": key}), \
                 patch.dict("sys.modules", {"deepseek_harness": SimpleNamespace(DeepSeekHarness=sdk)}):
                self.assertEqual(main(run.directory), 0)
            result = json.loads((run.directory / "worker-result.json").read_text())
            self.assertEqual(result["status"], "failed")
            if error:
                self.assertEqual(result["error"], error["message"].replace(key, "[REDACTED]"))
                self.assertEqual(result["error_code"], error["code"])
            else:
                self.assertEqual(result["error"], "Agent ended with error")
            for path in run.directory.rglob("*"):
                if path.is_file():
                    self.assertNotIn(key, path.read_text(), str(path))

    def test_provider_errors_survive_both_worker_paths(self):
        errors = [
            {"message": "Tool call validation failed: attempted to call tool 'cat'", "code": "PI_AI_ERROR"},
            {"message": "429: Rate limit reached; key fixture-private-key", "code": "RATE_LIMIT"},
            {"message": "Connection error.", "code": "TRANSPORT"},
            {},
        ]
        for rq1 in (False, True):
            for error in errors:
                with self.subTest(rq1=rq1, code=error.get("code")):
                    self.check_failure(rq1, error)
