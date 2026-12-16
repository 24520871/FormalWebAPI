"""UNIT ONLY: mocked provider/backend validate orchestration, never model scores."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.config import load_settings
from srcfa.agents.provider import Completion,TokenUsage
from srcfa.config import Config,ROOT
from srcfa.storage.artifacts import ArtifactStore
from srcfa.vampi.dataset import load_endpoints
from srcfa.vampi.contracts import CRITERIA
from srcfa.vampi.runner import run_endpoint,run_dataset


class UnitBackend:
    def __init__(self,store,endpoint,config,budget):
        self.store,self.endpoint,self.config=store,endpoint,config
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def build(self,body):
        return {'status':'PASS','checks':{name:{'status':'PASS'} for name in ('term','implementation','audit','runner')},
                'workspace':body,'diagnostics':[]}
    def reference(self,case):
        outcome={'status':200,'body':{'mode':case['mode']},'body_kind':'json',
                 'headers':{'Content-Type':'application/json'},'exception':None,'state':deepcopy(case['state'])}
        return {'ok':True,'result':{'case_id':case['case_id'],'request':{},'before':deepcopy(case['state']),
                'outcome':outcome,'trace':{'arcs':[]},'versions':{'unit':'fake'}}}
    def execute(self,body,case,source):
        outcome=deepcopy(source['outcome'])
        if body=='wrong' and case['mode']==1 or body=='regression':
            outcome['body']={'mode':-1}
        return {'case_id':case['case_id'],'outcome':outcome}


class UnitProvider:
    def __init__(self,bodies): self.bodies=iter(bodies)
    def complete(self,messages,**limits):
        contract=json.loads(messages[-1].content)
        body=next(self.bodies)
        return Completion(schema_version=1,request_id='unit',requested_model='unit-fake',reported_model='unit-fake',
            provider='unit-only',content=json.dumps({'schema_version':1,'kind':'implementation',
            'base_candidate_id':contract['base_candidate_id'],'lean_body':body}),finish_reason='stop',
            usage=TokenUsage(input_tokens=1,output_tokens=1))


class CompileFailureBackend(UnitBackend):
    def build(self,body):
        if body.startswith('broken'):
            return {'status':'FAIL','checks':{'term':{'status':'FAIL','diagnostic':'unit syntax error'}},
                    'workspace':None,'diagnostics':['unit syntax error']}
        return super().build(body)


class VampiLoopTests(unittest.TestCase):
    def test_repair_rejects_regression_freezes_winner_and_scores_records(self):
        config=Config.model_validate({'schema_version':1,'vampi':{'endpoints':['home']},
            'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
            'loop':{'max_total_input_tokens':393216}})
        endpoint=load_endpoints(config)[0]
        settings=load_settings(ROOT/'harness/config.nvidia-vampi.example.yaml')
        with tempfile.TemporaryDirectory() as temp:
            parent=ArtifactStore.create(Path(temp))
            result=run_endpoint(endpoint,config,settings,parent.run,None,
                                provider=UnitProvider(['wrong','regression','correct']),backend_class=UnitBackend)
            self.assertEqual(result['status'],'ACCEPTED_EMPIRICAL',result)
            self.assertEqual(result['efficiency']['model_calls'],3)
            self.assertEqual(result['initial_fixed']['matched'],2)
            self.assertEqual(result['final_fixed']['matched'],4)
            self.assertEqual(result['criteria']['regression_preservation']['denominator'],2)
            self.assertEqual(result['criteria']['regression_preservation']['numerator'],1)
            self.assertIsNone(result['criteria']['formal_equivalence']['score'])
            self.assertTrue((Path(result['directory'])/'final/Implementation.lean').is_file())

    def test_compile_repairs_continue_past_no_progress_threshold_when_disabled(self):
        config=Config.model_validate({'schema_version':1,'vampi':{
            'endpoints':['home'],'require_evaluation_before_next_endpoint':True},
            'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
            'loop':{'max_total_input_tokens':393216,'max_no_progress_rounds':1,'stop_on_no_progress':False}})
        endpoint=load_endpoints(config)[0]
        settings=load_settings(ROOT/'harness/config.nvidia-vampi.example.yaml')
        with tempfile.TemporaryDirectory() as temp:
            parent=ArtifactStore.create(Path(temp))
            result=run_endpoint(endpoint,config,settings,parent.run,None,
                provider=UnitProvider(['broken-one','broken-two','correct']),backend_class=CompileFailureBackend)
            self.assertEqual(result['status'],'ACCEPTED_EMPIRICAL',result)
            self.assertEqual(result['efficiency']['model_calls'],3)
            self.assertTrue(result['evaluation_complete'])
            criteria=json.loads((Path(result['directory'])/'final/criteria.json').read_text())
            self.assertEqual(set(criteria),set(CRITERIA))

    def test_dataset_does_not_start_next_endpoint_after_uncompiled_budget_exhaustion(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{'NVIDIA_API_KEY':'unit-secret'}), \
                patch('srcfa.vampi.runner.wheel_files',return_value={}):
            config=Config.model_validate({'schema_version':1,'dataset':'vampi','output_dir':temp,
                'endpoint_config':'harness/config.nvidia-vampi.example.yaml','allow_unpinned_model':True,
                'vampi':{'endpoints':['home','user_me'],'require_evaluation_before_next_endpoint':True},
                'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
                'loop':{'max_model_calls':2,'max_repair_rounds':1,'max_total_input_tokens':393216,
                        'max_no_progress_rounds':1,'stop_on_no_progress':False}})
            started=[]
            def provider(endpoint):
                started.append(endpoint.name)
                return UnitProvider(['broken-one','broken-two'])
            result=run_dataset(config,provider_factory=provider,backend_class=CompileFailureBackend)
            self.assertEqual(len(started),1)
            self.assertEqual(result['status'],'INCOMPLETE')
            self.assertEqual(result['blocked_endpoint']['task_id'],started[0])
            self.assertEqual(result['blocked_endpoint']['endpoint_reason'],'REPAIR_LIMIT_REACHED')
            run=Path(result['directory'])
            rows=json.loads((run/'final/tasks.json').read_text())
            self.assertFalse(rows[0]['evaluation_complete'])
            self.assertEqual(rows[0]['efficiency']['model_calls'],2)
            self.assertEqual(set(rows[0]['criteria']),set(CRITERIA))
            self.assertEqual(result['scores']['not_run_tasks'],1)
            self.assertTrue((run/'checkpoints/000001/scores.json').is_file())

    def test_rejected_challenger_diagnostics_reach_next_repair_while_best_candidate_is_preserved(self):
        class RecordingProvider(UnitProvider):
            def __init__(self):
                super().__init__(['wrong','broken-trial','correct'])
                self.contracts=[]
            def complete(self,messages,**limits):
                self.contracts.append(json.loads(messages[-1].content))
                return super().complete(messages,**limits)
        config=Config.model_validate({'schema_version':1,'vampi':{
            'endpoints':['home'],'require_evaluation_before_next_endpoint':True},
            'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
            'loop':{'max_total_input_tokens':393216,'stop_on_no_progress':False}})
        endpoint=load_endpoints(config)[0]
        settings=load_settings(ROOT/'harness/config.nvidia-vampi.example.yaml')
        provider=RecordingProvider()
        with tempfile.TemporaryDirectory() as temp:
            parent=ArtifactStore.create(Path(temp))
            result=run_endpoint(endpoint,config,settings,parent.run,None,
                provider=provider,backend_class=CompileFailureBackend)
            self.assertEqual(result['status'],'ACCEPTED_EMPIRICAL')
            third=provider.contracts[2]
            self.assertEqual(third['current_lean_body'],'wrong')
            rejected=third['feedback']['last_rejected_candidate']
            self.assertEqual(rejected['lean_body'],'broken-trial')
            self.assertEqual(rejected['verification']['build']['diagnostics'],['unit syntax error'])

    def test_dataset_publishes_ten_criteria_and_checkpoint_before_next_endpoint(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{'NVIDIA_API_KEY':'unit-secret'}), \
                patch('srcfa.vampi.runner.wheel_files',return_value={}):
            config=Config.model_validate({'schema_version':1,'dataset':'vampi','output_dir':temp,
                'endpoint_config':'harness/config.nvidia-vampi.example.yaml','allow_unpinned_model':True,
                'vampi':{'endpoints':['home','user_me'],'require_evaluation_before_next_endpoint':True},
                'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
                'loop':{'max_total_input_tokens':393216,'stop_on_no_progress':False}})
            started=[]
            def provider(endpoint):
                if started:
                    parent=next(Path(temp).glob('run-*'))
                    rows=json.loads((parent/'checkpoints/000001/tasks.json').read_text())
                    self.assertEqual(rows[0]['task_id'],started[0])
                    self.assertTrue(rows[0]['evaluation_complete'])
                    criteria=json.loads((Path(rows[0]['directory'])/'final/criteria.json').read_text())
                    self.assertEqual(set(criteria),set(CRITERIA))
                started.append(endpoint.name)
                return UnitProvider(['correct'])
            result=run_dataset(config,provider_factory=provider,backend_class=UnitBackend)
            self.assertEqual(len(started),2)
            self.assertEqual(result['status'],'COMPLETED')
            self.assertIsNone(result['blocked_endpoint'])
            self.assertEqual(result['scores']['attempted_tasks'],2)

    def test_completed_scoring_includes_adaptive_counterexamples_without_claiming_acceptance(self):
        config=Config.model_validate({'schema_version':1,'vampi':{
            'endpoints':['home'],'require_evaluation_before_next_endpoint':True},
            'verifier':{'fixed_dev_cases':4,'adaptive_case_budget':2,'shrink_executions':0},
            'loop':{'max_model_calls':1,'max_repair_rounds':0,'max_total_input_tokens':393216,
                    'stop_on_no_progress':False}})
        endpoint=load_endpoints(config)[0]
        settings=load_settings(ROOT/'harness/config.nvidia-vampi.example.yaml')
        with tempfile.TemporaryDirectory() as temp:
            parent=ArtifactStore.create(Path(temp))
            result=run_endpoint(endpoint,config,settings,parent.run,None,
                provider=UnitProvider(['wrong']),backend_class=UnitBackend)
            self.assertTrue(result['evaluation_complete'])
            self.assertEqual(result['assurance'],'NONE')
            report=json.loads((Path(result['directory'])/'final/report.json').read_text())
            self.assertTrue(report['adaptive_complete'])
            self.assertGreater(report['planned'],4)
            self.assertGreater(report['mismatched'],0)
            self.assertEqual(result['criteria']['semantic_equivalence']['status'],'FAIL')
