"""Source-oracle evidence and ten distinct criteria; no reference Lean matching."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from harness.progress import emit
from ..serialization import canonical_bytes, digest
from ..storage.artifacts import write_once
from .contracts import difference, metric
from .dataset import case_key


def outcome_shape(value):
    if not isinstance(value,dict) or set(value)!={"status","body","body_kind","headers","exception","state"}:
        return False
    if value["status"] is not None and type(value["status"]) is not int:
        return False
    if value["exception"] is not None and not isinstance(value["exception"],str):
        return False
    if not isinstance(value["headers"],dict) or any(type(k) is not str or type(v) is not str for k,v in value["headers"].items()):
        return False
    if value["body_kind"] not in {"json","text","empty","exception"}:
        return False
    if (value["exception"] is None)!=(value["status"] is not None):
        return False
    if (value["body_kind"]=="exception")!=(value["exception"] is not None):
        return False
    if value["status"]==204 and (value["body_kind"]!="empty" or value["body"] is not None):
        return False
    if set(value["headers"])!=(set() if value["exception"] is not None else {"Content-Type"}):
        return False
    state=value["state"]
    if not isinstance(state,dict) or set(state)!={"users","books"} or not all(isinstance(state[k],list) for k in state):
        return False
    for rows,fields in ((state["users"],{"id":int,"username":str,"password":str,"email":str,"admin":bool}),
                        (state["books"],{"id":int,"book_title":str,"secret_content":str,"user_id":int})):
        for row in rows:
            if not isinstance(row,dict) or set(row)!=set(fields):
                return False
            for key,kind in fields.items():
                if not (key=="user_id" and row[key] is None) and type(row[key]) is not kind:
                    return False
                if kind is int and row[key] is not None and not -(2**63)<=row[key]<2**63:
                    return False
    return True


class Evaluator:
    def __init__(self,backend):
        self.backend=backend
        self.cache,self.invalid={},set()
        self.reference_executions=self.target_executions=self.cache_hits=0
        self.witnesses={}
        self.generated_witnesses=set()
        self.confirmed_witnesses=set()

    def source(self,case,*,fresh=False):
        key=case_key(case)
        if key in self.invalid:
            return None
        if key in self.cache and not fresh:
            self.cache_hits+=1
            if self.cache_hits%8:
                value=deepcopy(self.cache[key])
                value["case_id"]=case["case_id"]
                return value
        replies=[]
        for _ in range(2):
            self.reference_executions+=1
            raw=self.backend.reference(case)
            value=raw.get("result") if raw.get("ok") is True else None
            if not isinstance(value,dict) or value.get("case_id")!=case["case_id"] or not outcome_shape(value.get("outcome")):
                self.invalid.add(key)
                write_once(self.backend.store.run,"oracle-invalid/"+key[7:]+".json",canonical_bytes({"case_id":case["case_id"],"response":raw}))
                return None
            replies.append(value)
        previous=deepcopy(self.cache.get(key))
        if previous is not None:
            previous["case_id"]=case["case_id"]
        if difference(replies[0],replies[1]) or previous is not None and difference(previous,replies[0]):
            self.invalid.add(key)
            write_once(self.backend.store.run,"oracle-invalid/"+key[7:]+".json",canonical_bytes({"case_id":case["case_id"],"reason":"SOURCE_NONDETERMINISTIC"}))
            return None
        if key not in self.cache:
            write_once(self.backend.store.run,"oracle/"+key[7:]+".json",canonical_bytes(replies[0]))
        self.cache[key]=replies[0]
        return replies[0]

    def target(self,build,case,source):
        self.target_executions+=1
        reply=self.backend.execute(build["workspace"],case,source)
        if not isinstance(reply,dict) or reply.get("case_id")!=case["case_id"] or not outcome_shape(reply.get("outcome")):
            return None
        return reply["outcome"]

    def case(self,build,case):
        source=self.source(case)
        if source is None:
            return {"input":case,"status":"SOURCE_UNRESOLVED","reference":None,"actual":None,"confirmed":False}
        actual=self.target(build,case,source)
        diff=difference(source["outcome"],actual)
        confirmed=diff is None
        if diff and actual is not None:
            witness_key=(build['workspace'],case_key(case))
            self.generated_witnesses.add(witness_key)
            replay_source=self.source(case,fresh=True)
            replay_actual=self.target(build,case,source)
            confirmed=(replay_source is not None and difference(source,replay_source) is None and difference(actual,replay_actual) is None)
            if confirmed:
                self.confirmed_witnesses.add(witness_key)
            if replay_source is None:
                return {"input":case,"status":"SOURCE_UNRESOLVED","reference":None,"actual":actual,"confirmed":False}
        return {"input":case,"status":"MATCH" if diff is None else "COUNTEREXAMPLE" if confirmed else "TARGET_UNRESOLVED",
                "reference":source,"actual":actual,"difference":diff,"confirmed":confirmed}

    def evaluate(self,identity,build,corpus,*,adaptive=False):
        evidence=[]
        emit("srcfa_suite",candidate=identity,planned=len(corpus),adaptive=adaptive)
        if build["status"]=="PASS":
            for index,case in enumerate(corpus,1):
                emit("srcfa_case_start",index=index,planned=len(corpus),case_id=case["case_id"])
                record=self.case(build,case)
                evidence.append(record)
                emit("srcfa_case_end",index=index,planned=len(corpus),case_id=case["case_id"],
                     comparison="MATCH" if record["status"]=="MATCH" else "RETURN_MISMATCH" if record["status"]=="COUNTEREXAMPLE" else "SOURCE_UNRESOLVED",
                     confirmed=record["confirmed"])
                if record["status"]=="COUNTEREXAMPLE":
                    key="ce-"+digest(canonical_bytes([identity,case]))[7:31]
                    if key not in self.witnesses:
                        item={"id":key,"candidate_id":identity,"original_input":case,"minimized_input":None,
                              "evidence":record,"shrink_status":"NOT_RUN"}
                        write_once(self.backend.store.run,"counterexamples/"+key+".json",canonical_bytes(item))
                        self.witnesses[key]=item
        return report(self.backend.endpoint,identity,build,corpus,evidence,self.backend.config,adaptive)

    def shrink(self,identity,build,record):
        """Bounded source+target replay, preserving the observed difference class."""
        limit=self.backend.config.verifier.shrink_executions
        before=self.reference_executions+self.target_executions
        original=record
        current=record
        history=[]
        inputs=[]
        case=record['input']
        for name in ('target',):
            if case[name]:
                value=deepcopy(case)
                value[name]=''
                inputs.append(value)
        if isinstance(case['body'],dict):
            for name,value in case['body'].items():
                if isinstance(value,str) and value:
                    changed=deepcopy(case)
                    changed['body'][name]=''
                    inputs.append(changed)
        for name in ('books','users'):
            if case['state'][name]:
                changed=deepcopy(case)
                changed['state'][name]=changed['state'][name][:1]
                inputs.append(changed)
        def category(value):
            d=value.get('difference') or {}
            return (d.get('kind'),d.get('pointer','').split('/')[1:2])
        for changed in inputs:
            if self.reference_executions+self.target_executions-before+6>limit:
                break
            if len(canonical_bytes(changed))>=len(canonical_bytes(current['input'])):
                continue
            changed['case_id']='vampi-'+case_key(changed)[7:31]
            tested=self.case(build,changed)
            if tested['status']=='COUNTEREXAMPLE' and tested['confirmed'] and category(tested)==category(original):
                history.append(current['input']['case_id'])
                current=tested
        if current is original:
            return None
        key='ce-'+digest(canonical_bytes([identity,current['input']]))[7:31]+'-minimized'
        receipt={'id':key,'candidate_id':identity,'original_input':original['input'],'minimized_input':current['input'],
                 'evidence':current,'shrink_status':'REPLAY_CONFIRMED','history':history,
                 'executions':self.reference_executions+self.target_executions-before}
        if key not in self.witnesses:
            write_once(self.backend.store.run,'counterexamples/'+key+'.json',canonical_bytes(receipt))
            self.witnesses[key]=receipt
        return current['input']


def report(endpoint,identity,build,corpus,evidence,config,adaptive):
    compiled=build["status"]=="PASS"
    syntax_pass=all(build.get("checks",{}).get(name,{}).get("status")=="PASS" for name in ("term","implementation"))
    planned=len(corpus)
    resolved=[e for e in evidence if e["reference"] is not None]
    matches=[e for e in evidence if e["status"]=="MATCH" and e["confirmed"]]
    mismatch=[e for e in evidence if e["status"]=="COUNTEREXAMPLE"]
    hit=set()
    for e in resolved:
        arcs={tuple(x) for x in e["reference"]["trace"]["arcs"]}
        hit.update(b["id"] for b in endpoint.branches
                   if any(b["line"]<=origin<=b["condition_end"] and b["successor"]<=target<=b["successor_end"]
                          for origin,target in arcs))
    uncovered=[b for b in endpoint.branches if b["id"] not in hit]
    branch_agreement=0
    for branch in endpoint.branches:
        relevant=[]
        for value in resolved:
            if any(branch['line']<=origin<=branch['condition_end'] and branch['successor']<=target<=branch['successor_end']
                   for origin,target in value['reference']['trace']['arcs']):
                relevant.append(value)
        if relevant and all(value['status']=='MATCH' for value in relevant):
            branch_agreement+=1
    coverage_ok=not endpoint.branches or len(hit)/len(endpoint.branches)>=config.vampi.branch_threshold
    complete=len(evidence)==planned and len(resolved)==planned
    accepted=compiled and complete and len(matches)==planned and coverage_ok and adaptive
    agreed=compiled and complete and len(matches)==planned and coverage_ok
    types=sum(e["actual"] is not None and outcome_shape(e["actual"]) for e in resolved)
    state_match=sum(e["actual"] is not None and difference(e["reference"]["outcome"]["state"],e["actual"]["state"]) is None for e in resolved)
    exception_match=sum(e["actual"] is not None and e["reference"]["outcome"]["exception"]==e["actual"]["exception"] for e in resolved)
    criteria={
        "syntactic_correctness":metric("PASS" if syntax_pass else "FAIL",int(syntax_pass),1,evidence=("report.json#/build",)),
        "type_compatibility":metric("PASS" if compiled and types==len(resolved) else "FAIL" if compiled else "NOT_RUN",
                                    int(compiled)+types,1+len(resolved),reason="Fixed Request → Json → Observation interface plus exact result/state codec checks"),
        "translation_completeness":metric("COMPLETE_ON_TESTED_SCOPE" if agreed else "PARTIAL" if compiled else "MISSING_IMPLEMENTATION",
                 int(compiled)+int(complete and len(matches)==planned)+branch_agreement,2+len(endpoint.branches),
                 reason="Required declaration, full corpus behavior and agreement on exercised source branches; global dependency/logic completeness is not proved"),
        "semantic_equivalence":metric("PASS_ON_TESTS" if agreed else "FAIL" if mismatch else "UNRESOLVED",len(matches),len(resolved),
                                      reason="Complete declared observation: status, body, headers, state and exception; empirical scope only"),
        "behavioral_coverage":metric("PASS_ON_TESTS" if coverage_ok and complete else "UNCOVERED_BRANCHES" if uncovered else "NOT_RUN",
                                     len(hit),len(endpoint.branches),reason="Original handler if-statement arcs; zero branches is not a measured 100%"),
        "state_transition_equivalence":metric("PASS_ON_TESTS" if complete and state_match==planned else "UNRESOLVED" if not resolved else "FAIL",
                                               state_match,len(resolved)),
        "exception_equivalence":metric("PASS_ON_TESTS" if complete and exception_match==planned else "UNRESOLVED" if not resolved else "FAIL",
                                       exception_match,len(resolved),reason="Normal return vs uncaught exception class; infrastructure failures never count as exceptions"),
        "formal_equivalence":metric("UNKNOWN",reason="Unresolved: no kernel-checked relation between Python source semantics and this frozen Lean transition"),
        "formal_correctness":metric("NOT_RUN",reason="No fixed property proof/refutation submitted and audited; empirical evidence cannot discharge this criterion"),
        "regression_preservation":metric("NOT_APPLICABLE",reason="No eligible challenger comparison recorded yet"),
    }
    for name,value in criteria.items():
        if not value['evidence']:
            value['evidence']=['proof.json'] if name.startswith('formal_') else ['report.json#/cases']
    return {"schema_version":1,"task_id":endpoint.name,"candidate_id":identity,
            "status":"ACCEPTED_EMPIRICAL" if accepted else "DEV_PASS" if agreed else "REPAIR_REQUIRED",
            "build":build,"criteria":criteria,"cases":evidence,"planned":planned,"executed":len(evidence),
            "matched":len(matches),"mismatched":len(mismatch),"source_unresolved":len(evidence)-len(resolved),
            "target_unresolved":sum(e["status"]=="TARGET_UNRESOLVED" for e in evidence),
            "not_run":planned-len(evidence),"uncovered_branches":uncovered,"adaptive_complete":adaptive,
            "reference_exception_cases":sum(e["reference"]["outcome"]["exception"] is not None for e in resolved),
            "declaration_coverage":metric('PRESENT' if compiled else 'MISSING',int(compiled),1),
            "abstraction_scope":"parsed_request_handler_with_validated_dependencies","formal":"NOT_RUN"}


def evaluation_complete(report):
    """A measured result may fail tests; unexecuted or unresolved cases cannot count."""
    if not report or report.get("build", {}).get("status") != "PASS":
        return False
    planned = report.get("planned", 0)
    cases = report.get("cases", [])
    return (report.get("adaptive_complete") is True and planned > 0
            and report.get("executed") == planned == len(cases)
            and report.get("not_run") == 0
            and report.get("source_unresolved") == report.get("target_unresolved") == 0
            and all(c.get("confirmed") is True and c.get("status") in ("MATCH", "COUNTEREXAMPLE") for c in cases))


def select(incumbent,challenger,reports):
    new=reports[challenger]
    if new["build"]["status"]!="PASS":
        return incumbent,"POLICY_OR_BUILD_REJECTED",None
    if incumbent is None:
        return challenger,"FIRST_COMPILABLE",None
    old=reports[incumbent]
    if [e["input"] for e in old["cases"]]!=[e["input"] for e in new["cases"]]:
        raise ValueError("selection requires exactly the same corpus")
    old_matches={e["input"]["case_id"] for e in old["cases"] if e["status"]=="MATCH"}
    new_matches={e["input"]["case_id"] for e in new["cases"] if e["status"]=="MATCH"}
    lost=sorted(old_matches-new_matches)
    if lost:
        return incumbent,"REGRESSION_REJECTED",lost
    return (challenger,"IMPROVED",[]) if (new["matched"],-len(new["uncovered_branches"]))>(old["matched"],-len(old["uncovered_branches"])) else (incumbent,"NO_IMPROVEMENT",[])
