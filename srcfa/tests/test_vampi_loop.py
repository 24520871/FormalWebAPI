"""UNIT ONLY: mocked provider/backend validate orchestration, never model scores."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from harness.config import load_settings
from srcfa.agents.provider import Completion,TokenUsage
from srcfa.config import Config,ROOT
from srcfa.storage.artifacts import ArtifactStore
from srcfa.vampi.dataset import load_endpoints
from srcfa.vampi.runner import run_endpoint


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
