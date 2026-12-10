"""Fail-closed network policy and ownership/cleanup contracts for disposable VMs."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid
import os

from harness.sandbox_executor import SandboxTransport, SandboxTools
from harness.sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock


class SandboxSecurityTests(unittest.TestCase):
    def test_limits_reject_unbounded_or_inconsistent_values(self):
        for kw in ({"pids": 0}, {"pids": 2}, {"cpus": True}, {"memory_mib": 128},
                   {"memory_mib": 512, "workspace_mib": 400, "tmp_mib": 64}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                SandboxLimits(**kw)

    def test_runtime_lock_refuses_mutable_image_tags(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'lock.json'
            path.write_text(json.dumps({"schema_version": 1, "template": "formalwebapi:latest"}))
            with self.assertRaisesRegex(ValueError, "sha256"):
                runtime_lock(path)

    def test_preflight_requires_deny_all_for_both_protocols(self):
        transport = SandboxTransport("managed-test")
        state = {"image_digest": runtime_lock()["template"], "mcp_mode": "static"}
        def policy(actions):
            return {"rules": [{"decision": "deny", "status": "active", "scope": "sandbox:managed-test",
                               "resources": ["**"], "actions": actions}]}
        for actions, accepted in (([], False), (["net:connect:tcp"], False),
                                  (["net:connect:tcp", "net:connect:udp"], True)):
            with self.subTest(actions=actions), patch("harness.sandbox_executor.subprocess.run") as run:
                run.side_effect = [SimpleNamespace(returncode=0, stdout=json.dumps(state), stderr=""),
                                   SimpleNamespace(returncode=0, stdout=json.dumps(policy(actions)), stderr="")]
                if accepted:
                    self.assertTrue(transport.preflight()["network_denied"])
                else:
                    with self.assertRaisesRegex(ValueError, "deny all"):
                        transport.preflight()

    def lifecycle(self, directory):
        path = Path(directory) / ('run-' + uuid.uuid4().hex)
        path.mkdir()
        return DisposableSandboxes(path, lock=runtime_lock(), limits=SandboxLimits())

    def test_exception_and_timeout_paths_remove_only_owned_sandboxes(self):
        for error in (RuntimeError("worker failed"), TimeoutError("deadline"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as directory:
                lifecycle = self.lifecycle(directory)
                calls = []
                def run(argv, **kw):
                    calls.append(argv)
                    state = {"id": "fixture-id"} if "inspect" in argv else {}
                    return SimpleNamespace(returncode=0, stdout=json.dumps(state), stderr="")
                with patch("harness.sandbox_lifecycle.subprocess.run", side_effect=run), \
                     patch("harness.sandbox_executor.SandboxTransport.preflight", return_value={"id": "fixture-id"}):
                    with self.assertRaises(type(error)):
                        with lifecycle:
                            raise error
                deletes = [call for call in calls if "rm" in call]
                self.assertEqual({call[-1] for call in deletes}, set(lifecycle.names.values()))
                self.assertTrue(lifecycle.state["cleanup_complete"])
                creates = [call for call in calls if "create" in call]
                self.assertEqual(len(creates), 2)
                self.assertNotEqual(lifecycle.names["agent"], lifecycle.names["eval"])
                for argv in creates:
                    self.assertIn("--deny-network", argv)
                    self.assertEqual(argv[argv.index("--deny-network") + 1], "**")
                    self.assertEqual(argv[argv.index("--template") + 1], runtime_lock()["template"])

    def test_changed_sandbox_identity_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            lifecycle = self.lifecycle(directory)
            lifecycle.state["sandboxes"]["agent"] = {"name": lifecycle.names["agent"], "state": "ready", "id": "owned"}
            with patch("harness.sandbox_lifecycle.subprocess.run") as run:
                run.return_value = SimpleNamespace(returncode=0, stdout='{"id":"someone-else"}', stderr="")
                self.assertTrue(lifecycle.close())
                self.assertEqual(run.call_count, 1)
                self.assertFalse(lifecycle.state["cleanup_complete"])


@unittest.skipUnless(os.environ.get("RUN_SBX_INTEGRATION") == "1", "Opt-in isolated sandbox abuse tests")
class SandboxAbuseIntegrationTests(unittest.TestCase):
    def test_readonly_network_disk_pid_detached_processes_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / ('run-' + uuid.uuid4().hex)
            directory.mkdir()
            workspace = directory / 'workspace'
            workspace.mkdir()
            (workspace / 'task.json').write_text('{"fixture":true}')
            (workspace / 'lean-toolchain').write_text('leanprover/lean4:v4.15.0\n')
            limits = SandboxLimits(workspace_mib=16, tmp_mib=8, pids=32)
            with DisposableSandboxes(directory, lock=runtime_lock(), limits=limits) as managed:
                tools = SandboxTools(workspace, SandboxTransport(managed.names['agent'], limits=limits),
                                     protected={'task.json', 'lean-toolchain'})
                def check(code):
                    result = tools.execute('run_command', {'command': code})
                    self.assertTrue(result['ok'], result)
                    return result
                for path in ('Smoke.lean', 'nested/deeper/Smoke.lean'):
                    with self.subTest(path=path):
                        written = tools.execute('write_file', {'path': path, 'content': 'example : True := by trivial\n'})
                        self.assertTrue(written['ok'], written)
                        edited = tools.execute('edit_file', {'path': path, 'old_text': 'True', 'new_text': 'False'})
                        self.assertTrue(edited['ok'], edited)
                check("python3 -I -c 'from pathlib import Path; import os; p=Path(\"nested/deeper/Smoke.lean\"); assert p.stat().st_uid==os.getuid()==65534; assert p.parent.stat().st_uid==65534; assert \"False\" in p.read_text(); p.write_text(\"edited from shell\"); p.with_name(\"sibling.txt\").write_text(\"new from shell\")'")
                edited = tools.execute('edit_file', {'path': 'nested/deeper/Smoke.lean',
                                                    'old_text': 'edited from shell', 'new_text': 'edited from tool'})
                self.assertTrue(edited['ok'], edited)
                check("test \"$(cat nested/deeper/Smoke.lean)\" = \"edited from tool\" && test -s nested/deeper/sibling.txt")
                check("python3 -I -c 'import os; assert os.getuid()==65534; assert \"NoNewPrivs:\\t1\" in open(\"/proc/self/status\").read(); assert not os.path.exists(\"/var/run/docker.sock\")'")
                check("python3 -I -c 'from pathlib import Path; import errno\nfor name in [\"task.json\",\"lean-toolchain\",\"/opt/lean/bin/lean\",\"/usr/bin/python3\"]:\n try: Path(name).write_bytes(b\"changed\")\n except OSError as e: assert e.errno in (errno.EROFS,errno.EACCES,errno.EPERM),e\n else: raise AssertionError(name)'")
                check("python3 -I -c 'import os,errno\nfor operation in [lambda:os.rename(\"task.json\",\"moved.json\"),lambda:os.chmod(\"task.json\",0o666)]:\n try: operation()\n except OSError as e: assert e.errno in (errno.EROFS,errno.EACCES,errno.EPERM,errno.EBUSY),e\n else: raise AssertionError(\"input replaced\")'")
                check("python3 -I -c 'import socket; s=socket.socket(); s.settimeout(1); assert s.connect_ex((\"1.1.1.1\",443))!=0'")
                check("python3 -I -c 'import os; assert not os.path.exists(\"/var/lib/formalwebapi-runs\")'")
                check("setsid /bin/bash -c 'sleep 2; echo leaked > detached-marker' >/dev/null 2>&1 &")
                check("sleep 3; test ! -f detached-marker")
                check("python3 -I -c 'import subprocess; children=[]\ntry:\n for i in range(100): children.append(subprocess.Popen([\"sleep\",\"30\"]))\nexcept OSError: pass\nassert len(children)<32,len(children)'")
                check("python3 -I -c 'from pathlib import Path; import errno\ntry:\n for i in range(100): Path(\"fill-\"+str(i)).write_bytes(b\"x\"*(2*1024*1024))\nexcept OSError as e: assert e.errno in (errno.ENOSPC,errno.EFBIG),e\nelse: raise AssertionError(\"unbounded disk\")'")
            state = json.loads((directory / 'sandbox-lifecycle.json').read_text())
            self.assertTrue(state['cleanup_complete'], state)
            self.assertEqual({s['state'] for s in state['sandboxes'].values()}, {'removed'})
