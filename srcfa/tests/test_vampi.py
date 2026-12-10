"""Unit evidence/metric tests; no original source is imported on the host."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from srcfa.config import Config,ROOT,load_config
from srcfa.serialization import canonical_bytes
from srcfa.vampi.contracts import CRITERIA,difference
from srcfa.vampi.dataset import load_endpoints,corpus,case_key
from srcfa.vampi.evaluation import report,select,outcome_shape
from srcfa.vampi.runner import aggregate,messages
from srcfa.vampi.templates import implementation


def observation():
    return {"status":200,"body":{"value":True},"body_kind":"json","headers":{"Content-Type":"application/json"},
            "exception":None,"state":{"users":[],"books":[]}}


class VampiUnitTests(unittest.TestCase):
    def setUp(self):
        self.config=load_config(ROOT/"configs/srcfa/vampi.yaml")
        self.endpoints=load_endpoints(self.config)

    def test_dataset_uses_all_original_endpoints_and_both_modes_without_lean_solutions(self):
        self.assertEqual(len(self.endpoints),14)
        for endpoint in self.endpoints:
            fixed=corpus(endpoint,self.config)
            adaptive=corpus(endpoint,self.config,adaptive=True,excluded={case_key(c) for c in fixed})
            self.assertEqual((len(fixed),len(adaptive)),(32,32))
            self.assertEqual({c['mode'] for c in fixed},{0,1})
            self.assertFalse({case_key(c) for c in fixed}&{case_key(c) for c in adaptive})
            self.assertTrue(all(name.endswith('.py') for name in endpoint.sources))
        selected=next(e for e in self.endpoints if e.name=='book_get_details')
        self.assertTrue(any(c['target']=='bookTitle77' for c in corpus(selected,self.config)))

    def test_unknown_endpoint_and_duplicate_modes_are_rejected(self):
        with self.assertRaises(ValueError):
            load_endpoints(Config(schema_version=1,vampi={'endpoints':['unknown']}))
        with self.assertRaises(ValueError):
            Config(schema_version=1,vampi={'modes':[1,1]})

    def test_json_comparator_preserves_sensitive_fields_types_and_order(self):
        for left,right in [(True,1),({'password':'original'},{'password':'changed'}),([1,2],[2,1]),(None,{}),({'a':1},{})]:
            self.assertIsNotNone(difference(left,right))
        self.assertIsNone(difference({'a':True,'b':[1]},{'b':[1],'a':True}))

    def test_outcome_shape_cannot_hide_missing_state_or_treat_failure_as_exception(self):
        self.assertTrue(outcome_shape(observation()))
        bad=observation()
        bad['status']=True
        self.assertFalse(outcome_shape(bad))
        bad=observation()
        bad['state']['users']=[{'username':'lost fields'}]
        self.assertFalse(outcome_shape(bad))
        self.assertFalse(outcome_shape({'error':'TIMEOUT'}))

    def test_policy_rejects_command_and_tactic_injection(self):
        for body in ['by exact reply 200 .null state','reply 200 .null state\nend SrcfaVampi.Generated\naxiom injected : False',
                     'IO.println "forged"','sorry','dbg_trace "forged"; reply 200 .null state','run_elab pure ()']:
            with self.subTest(body=body),self.assertRaises(ValueError):
                implementation(body)
        self.assertIn(b'def step',implementation('failure 404 "book not found" state'))

    def test_prompt_contains_source_contract_and_skill_without_expected_outputs(self):
        prompt=messages(self.endpoints[0],self.config,None,None,None)
        text=canonical_bytes([m.model_dump() for m in prompt]).decode()
        self.assertIn('Syntactic Correctness',text)
        self.assertIn('class User',text)
        self.assertIn('schemaError',text)
        self.assertNotIn('VampiFormal.',text)
        self.assertNotIn('expected_outcome',text)

    def test_no_executions_no_proofs_no_patches_never_score_as_complete(self):
        endpoint=self.endpoints[0]
        report_value=report(endpoint,'unit',{'status':'FAIL','checks':{}},[{'case_id':'unit'}],[],self.config,True)
        self.assertNotEqual(report_value['status'],'ACCEPTED_EMPIRICAL')
        self.assertEqual(report_value['not_run'],1)
        self.assertIsNone(report_value['criteria']['formal_equivalence']['score'])
        self.assertIsNone(report_value['criteria']['formal_correctness']['score'])
        self.assertIsNone(report_value['criteria']['regression_preservation']['score'])
        self.assertEqual(set(report_value['criteria']),set(CRITERIA))

    def test_regression_gate_rejects_loss_even_if_challenger_matches_more_cases(self):
        def value(matches):
            return {'build':{'status':'PASS'},'cases':[{'input':{'case_id':str(i)},'status':'MATCH' if i in matches else 'COUNTEREXAMPLE'} for i in range(4)],
                    'matched':len(matches),'uncovered_branches':[]}
        chosen,decision,lost=select('old','new',{'old':value({0}),'new':value({1,2,3})})
        self.assertEqual((chosen,decision,lost),('old','REGRESSION_REJECTED',['0']))

    def test_score_aggregation_retains_attempt_denominators_and_unknowns(self):
        value=report(self.endpoints[0],'unit',{'status':'FAIL','checks':{}},[{'case_id':'unit'}],[],self.config,True)
        row={'task_id':'unit','status':'BUDGET_EXHAUSTED','criteria':value['criteria'],
             'initial_fixed':{'matched':0,'planned':1},'final_fixed':{'matched':0,'planned':1}}
        scores=aggregate([row],14)
        self.assertEqual(scores['not_run_tasks'],13)
        self.assertEqual(scores['empirical_task_pass_rate']['denominator'],1)
        self.assertIsNone(scores['criteria']['formal_equivalence']['score'])
        self.assertIsNone(scores['overall_weighted_score'])
