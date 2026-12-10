"""Native SDK dispatch, argument validation and submission gates; fake model only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from harness.native_bridge import NativeToolBridge, TOOL_SCHEMAS, validate_arguments
from harness.interfaces import Endpoint, Settings
from harness.runner import prepare
from harness.skills import NoSkills
from harness.tasks import ROOT
from harness.verification import configure_runtime
from harness.progress import sdk_events


class NativeBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tools = Mock(root=self.root, command_timeout=30)
        self.tools.execute.return_value = {'ok': True, 'content': 'fixture'}
        self.evaluate = Mock(return_value={'status': 'verified', 'solved': True})
        self.bridge = NativeToolBridge(self.tools, required_outputs=('Candidate.lean',),
                                       evaluate=self.evaluate, max_calls=10, deadline=time.monotonic()+30,
                                       secret='private-fixture-key')

    def test_tool_schemas_and_validation_do_not_accept_host_aliases(self):
        self.assertEqual(set(TOOL_SCHEMAS), {'list_dir','read_file','write_file','edit_file','run_command','submit'})
        for name, args in [('read_file', {'filename': '/etc/passwd'}),
                           ('run_command', {'command': 'pwd', 'sandbox': 'host'}),
                           ('read_file', {'path': 'task.json', 'start_line': True}),
                           ('bash', {'command': 'pwd'}), ('list_dir', [])]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_arguments(name, args)
        result = self.bridge.call('write_file', {'filename': 'Candidate.lean', 'content': 'bad'})
        self.assertFalse(result['ok'])
        self.tools.execute.assert_not_called()

    def test_missing_files_are_not_submissions(self):
        result = self.bridge.call('submit', {})
        self.assertFalse(result['ok'])
        self.assertIn('Candidate.lean', result['error'])
        self.evaluate.assert_not_called()

    def test_rejected_submission_can_be_repaired_and_accepted_files_freeze(self):
        (self.root/'Candidate.lean').write_text('fixture')
        self.evaluate.side_effect = [{'status':'rejected','solved':False,'checks':[{'detail':'wrong statement'}]},
                                     {'status':'verified','solved':True}]
        self.assertFalse(self.bridge.call('submit', {})['accepted'])
        self.assertTrue(self.bridge.call('write_file', {'path':'Candidate.lean','content':'repaired'})['ok'])
        self.assertTrue(self.bridge.call('submit', {})['accepted'])
        self.tools.execute.reset_mock()
        self.assertFalse(self.bridge.call('run_command', {'command':'change submission'})['ok'])
        self.tools.execute.assert_not_called()
        self.assertEqual(len(self.bridge.submissions), 2)

    def test_needs_review_is_accepted_without_being_claimed_solved(self):
        (self.root/'Candidate.lean').write_text('fixture')
        self.evaluate.return_value={'status':'needs_review','solved':None}
        result=self.bridge.call('submit', {})
        self.assertTrue(result['accepted'])
        self.assertIsNone(result['evaluation']['solved'])

    def test_budget_and_deadline_stop_execution(self):
        self.bridge.max_calls=1
        self.assertTrue(self.bridge.call('list_dir', {'path':'.'})['ok'])
        self.assertFalse(self.bridge.call('read_file', {'path':'task.json'})['ok'])
        self.assertEqual(self.tools.execute.call_count,1)
        self.assertTrue(self.bridge.exhausted)
        self.bridge.deadline=time.monotonic()-1
        self.assertFalse(self.bridge.call('run_command', {'command':'pwd'})['ok'])
        self.assertEqual(self.tools.execute.call_count,1)

    def test_tool_results_redact_credentials(self):
        self.tools.execute.return_value={'ok':False,'error':'private-fixture-key'}
        result=self.bridge.call('run_command', {'command':'pwd'})
        self.assertNotIn('private-fixture-key',json.dumps(result))


@unittest.skipUnless(os.environ.get('RUN_DSH_INTEGRATION')=='1', 'Opt-in real SDK + native plugin with local fake model')
class NativeSDKIntegrationTests(unittest.TestCase):
    def test_native_tool_schema_result_feedback_and_submit(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from deepseek_harness import DeepSeekHarness
        received=[]
        # Invalid args are returned as tool feedback, not converted into host operations.
        calls=[('list_dir',{'path':'.'}),('read_file',{'filename':'task.json'}),
               ('read_file',{'path':'task.json'}),('submit',{})]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                received.append(body)
                index=len(received)-1
                if index<len(calls):
                    name,args=calls[index]
                    delta={'role':'assistant','content':None,'reasoning_content':'Inspect the public fixture.',
                           'tool_calls':[{'index':0,'id':f'call-{index}','type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
                    reason='tool_calls'
                else:
                    delta={'role':'assistant','content':'Completed the native tool fixture.'}; reason='stop'
                packet={'id':'fixture','object':'chat.completion.chunk','created':1,'model':body['model'],
                        'choices':[{'index':0,'delta':delta,'finish_reason':None}]}
                end={**packet,'choices':[{'index':0,'delta':{},'finish_reason':reason}],
                     'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}}
                data=('data: '+json.dumps(packet)+'\n\ndata: '+json.dumps(end)+'\n\ndata: [DONE]\n\n').encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{'NATIVE_FIXTURE_KEY':'fixture'}):
                settings=Settings(Endpoint('fixture',f'http://127.0.0.1:{server.server_port}/v1',api_key_env='NATIVE_FIXTURE_KEY'),output_dir=directory)
                run=prepare(next((ROOT/'benchmarks/vampi/benchmark_tasks').glob('T3*/*.json')),settings,NoSkills())
                configure_runtime(run.directory)
                tools=Mock(root=run.workspace,command_timeout=30)
                tools.execute.side_effect=lambda name,args: {'ok':True,'entries':['task.json']} if name=='list_dir' else {'ok':True,'content':'fixture input'}
                updates=[]
                with NativeToolBridge(tools,required_outputs=(),evaluate=lambda:{'status':'needs_review','solved':None},
                                      max_calls=10,deadline=time.monotonic()+30) as bridge:
                    with DeepSeekHarness(dsh_home=str(run.directory/'dsh-home'),cwd=str(run.workspace),profile='sdk-minimal',
                                         provider='webapi-model',model='fixture',patches=(str(run.directory/'runtime.patch.yaml'),),
                                         env={'FWA_TOOL_BRIDGE_SOCKET':str(bridge.socket_path)}) as sdk:
                        result=sdk.run('Inspect the public task using native tools and submit.',
                                       on_notification=lambda n:updates.extend(sdk_events(n.payload)))
                    self.assertEqual(result.finish_reason,'completed')
                    self.assertEqual(bridge.accepted,{'status':'needs_review','solved':None})
                    self.assertEqual([c['action'] for c in bridge.calls],['list_dir','read_file','read_file','submit'])
                    self.assertFalse(bridge.calls[1]['ok'])
                    self.assertTrue(bridge.calls[2]['ok'])
                self.assertTrue(all({t['function']['name'] for t in r['tools']}==set(TOOL_SCHEMAS) for r in received))
                self.assertIn('Missing arguments: path',json.dumps(received[2]['messages']))
                self.assertIn('fixture input',json.dumps(received[3]['messages']))
                self.assertTrue(any(e.get('text')=='Inspect the public fixture.' for e in updates),updates)
                self.assertTrue(any(e['kind']=='token_usage' for e in updates))
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)
