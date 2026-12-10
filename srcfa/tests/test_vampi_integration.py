"""Opt-in real VAmPI source / Lean tests; known test bodies are not model scores."""
from copy import deepcopy
import os
from pathlib import Path
import unittest

from srcfa.config import Config,ROOT
from srcfa.budget import Budget
from srcfa.serialization import canonical_bytes,digest
from srcfa.storage.artifacts import ArtifactStore,write_once
from srcfa.vampi.dataset import load_endpoints,corpus
from srcfa.vampi.backend import Backend
from srcfa.vampi.evaluation import Evaluator

BOOK_BODY=r'''
match authError req with
| some error => failure 401 error state
| none =>
  if !req.vulnerable && !(has req.auth "sub") then raised "KeyError" state
  else
    let principal := findUser state ((subject req).getD "")
    let found := (books state).find? fun b =>
      text (field b "book_title") == req.target &&
      (req.vulnerable || field b "user_id" == (principal.map (fun u => field u "id")).getD .null)
    match found with
    | none => failure 404 "Book not found!" state
    | some book =>
      match findUserId state (field book "user_id") with
      | none => raised "AttributeError" state
      | some owner => reply 200 (object [("book_title",field book "book_title"),
          ("secret",field book "secret_content"),("owner",field owner "username")]) state
'''


@unittest.skipUnless(os.environ.get('RUN_SRCFA_VAMPI_INTEGRATION')=='1','opt-in real VAmPI source/Lean integration')
class VampiIntegrationTests(unittest.TestCase):
    def test_original_source_both_modes_wrong_and_correct_lean_and_type_policy_gates(self):
        config=Config.model_validate({'schema_version':1,'vampi':{'endpoints':['book_get_details']},
                                    'verifier':{'fixed_dev_cases':12,'adaptive_case_budget':0,'shrink_executions':0}})
        endpoint=load_endpoints(config)[0]
        store=ArtifactStore.create(ROOT/'results/raw_outputs/srcfa-vampi-tests')
        with Backend(store,endpoint,config,Budget(config.loop)) as backend:
            evaluator=Evaluator(backend)
            fixed=list(corpus(endpoint,config))
            wrong=backend.build('failure 404 "Book not found!" state')
            self.assertEqual(wrong['status'],'PASS',wrong)
            bad=evaluator.evaluate(digest(b'unit-wrong'),wrong,fixed,adaptive=True)
            self.assertGreater(bad['mismatched'],0)
            correct=backend.build(BOOK_BODY)
            self.assertEqual(correct['status'],'PASS',correct)
            good=evaluator.evaluate(digest(b'unit-correct'),correct,fixed,adaptive=True)
            write_once(store.run,'known-candidate-report.json',canonical_bytes(good))
            self.assertEqual(good['matched'],12,good)
            self.assertFalse(good['uncovered_branches'],good['uncovered_branches'])
            self.assertEqual(good['status'],'ACCEPTED_EMPIRICAL')
            self.assertEqual(good['criteria']['formal_equivalence']['status'],'UNKNOWN')
            self.assertEqual(backend.build('true')['status'],'FAIL')
            self.assertEqual(backend.build('IO.println "forged"')['status'],'POLICY_REJECTED')
        self.assertTrue(backend.lifecycle.state['cleanup_complete'])

    def test_all_fourteen_handlers_execute_original_source_and_observe_state_exceptions(self):
        config=Config(schema_version=1)
        endpoints=load_endpoints(config)
        # Reuse only the trusted reference workspace; each case starts a fresh
        # Python process, fresh SQLite state and its selected mode.
        store=ArtifactStore.create(ROOT/'results/raw_outputs/srcfa-vampi-tests')
        with Backend(store,endpoints[0],config,Budget(config.loop)) as backend:
            observations={}
            for endpoint in endpoints:
                for case in corpus(endpoint,config)[:2]:
                    result=backend.reference(case)
                    self.assertTrue(result.get('ok'),(endpoint.name,result))
                    observations[(endpoint.name,case['mode'])]=result['result']
            email=observations[('user_update_email',1)]
            self.assertEqual(email['outcome']['status'],204)
            self.assertNotEqual(email['before'],email['outcome']['state'])
            book=observations[('book_get_details',1)]
            self.assertEqual(book['outcome']['body']['owner'],'name2')
            self.assertEqual(observations[('book_get_details',0)]['outcome']['status'],404)
            target=next(e for e in endpoints if e.name=='user_update_password')
            case=deepcopy(corpus(target,config)[0])
            case['auth']='nosub'
            case['mode']=0
            result=backend.reference(case)
            self.assertTrue(result['ok'],result)
            self.assertEqual(result['result']['outcome']['exception'],'KeyError')
            write_once(store.run,'source-smoke.json',canonical_bytes({str(k):v for k,v in observations.items()}))
        self.assertTrue(backend.lifecycle.state['cleanup_complete'])
