"""Separate disposable source/Lean sandboxes with fixed RPC and audited terms."""
from __future__ import annotations

import base64
import re
import subprocess
import time
import uuid

from harness.progress import emit
from harness.sandbox_executor import SandboxTransport
from harness.sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock

from ..config import ROOT
from ..serialization import safe_read, canonical_bytes, parse_json, digest
from ..storage.artifacts import write_once
from ..executors.sandbox_backend import classify
from .templates import files


def wheel_files(config):
    lock=parse_json(safe_read(ROOT,config.vampi.wheel_lock))
    values={}
    for item in lock["packages"]:
        name=item["filename"]
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",name):
            raise ValueError("invalid runtime wheel filename")
        value=safe_read(ROOT,lock["directory"]+"/"+name,limit=4_194_304)
        if digest(value)!="sha256:"+item["sha256"]:
            raise ValueError("runtime wheel hash mismatch")
        values["wheels/"+name]=value
    if not values:
        raise ValueError("VAmPI runtime is not prepared")
    return values


class Backend:
    def __init__(self,store,endpoint,config,budget):
        self.store,self.endpoint,self.config,self.budget=store,endpoint,config,budget
        self.lock=runtime_lock(config.repository_path(config.runtime_lock))
        self.limits=SandboxLimits()
        self.lifecycle=DisposableSandboxes(store.run,lock=self.lock,limits=self.limits)
        self.serial=0
        self.workspaces=[]

    def rpc(self,transport,remote,action,args,timeout):
        remaining=self.budget.snapshot()["remaining_wall_s"]
        if remaining<=0:
            from ..budget import BudgetExhausted
            raise BudgetExhausted("worker deadline exhausted")
        argv=args.get("argv",[])
        worker="Python" if transport is self.reference_transport else "Lean"
        operation=argv[3] if len(argv)>3 and argv[2]=="Driver.py" else action
        emit("srcfa_worker",worker=worker,operation=operation,status="running")
        started=time.monotonic()
        try:
            result=transport.call(remote,action,args,timeout=min(timeout,remaining))
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
            result={"ok":False,"error":type(error).__name__}
        self.serial+=1
        write_once(self.store.run,f"evidence/worker-{self.serial:06d}.json",canonical_bytes({
            "stage":action,"argv":argv,"result":result,"elapsed_s":round(time.monotonic()-started,6)}))
        emit("srcfa_worker",worker=worker,operation=operation,
             status=classify(result) if action=="command" else "OK" if result.get("ok") else "INFRA_ERROR")
        return result

    def new(self,transport,values):
        remote="/var/lib/formalwebapi-runs/srcfa-vampi-"+uuid.uuid4().hex
        result=self.rpc(transport,remote,"init",{"files":{k:base64.b64encode(v).decode() for k,v in values.items()}},30)
        if not result.get("ok"):
            raise RuntimeError("VAmPI worker initialization failed; inspect evidence")
        self.workspaces.append((transport,remote))
        return remote

    def __enter__(self):
        wheels=wheel_files(self.config)  # Fail before creating guests if packages are missing.
        self.lifecycle.__enter__()
        try:
            self.reference_transport=SandboxTransport(self.lifecycle.names["agent"],lock=self.lock,limits=self.limits)
            self.candidate_transport=SandboxTransport(self.lifecycle.names["eval"],lock=self.lock,limits=self.limits)
            self.reference_root=self.new(self.reference_transport,{**wheels,
                "Reference.py":safe_read(ROOT,"srcfa/vampi/reference_worker.py"),
                **{"source/"+k:v for k,v in self.endpoint.sources.items()}})
            return self
        except BaseException:
            self.lifecycle.close()
            raise

    def __exit__(self,*exc):
        return self.lifecycle.__exit__(*exc)

    def command(self,remote,stage,nonce="0"*32):
        return self.rpc(self.candidate_transport,remote,"command",{"argv":["python3","-I","Driver.py",stage,nonce]},
                        self.config.verifier.build_timeout_s)

    def build(self,body):
        try:
            values=files(body)
        except ValueError as error:
            return {"status":"POLICY_REJECTED","checks":{},"diagnostics":[str(error)],"workspace":None}
        remote=self.new(self.candidate_transport,values)
        checks={}
        for stage in ("common","term","implementation","audit","runner"):
            emit("srcfa_stage",stage="COMPILE" if stage in {"common","term","implementation"} else
                 "DEPENDENCY_AUDIT" if stage=="audit" else "INTERFACE_CHECK")
            nonce=uuid.uuid4().hex
            raw=self.command(remote,stage,nonce)
            passed=classify(raw)=="OK"
            if stage=="audit" and passed:
                prefix="PROOF_CHECK_RESULT "+nonce+" "
                receipts=[parse_json(line[len(prefix):]) for line in raw.get("stdout","").splitlines() if line.startswith(prefix)]
                target="SrcfaVampi.Generated.step"
                passed=(len(receipts)==1 and receipts[0].get("result")=="PASS"
                        and target in receipts[0].get("declaration_names",[])
                        and all(n==target or n.startswith(target+".") for n in receipts[0].get("declaration_names",[]))
                        and isinstance(receipts[0].get("unsafe_declarations"),list)
                        and all(re.fullmatch(re.escape(target)+r"(?:\.(?:_rarg|_redArg|_closed_[0-9]+|_lambda_[0-9]+|_lam_[0-9]+|match_[0-9]+))*\._cstage[0-9]+",n)
                                for n in receipts[0]["unsafe_declarations"]))
            elif raw.get("stdout") or raw.get("stderr"):
                passed=False
            checks[stage]={"status":"PASS" if passed else classify(raw) if classify(raw)!="OK" else "FAIL",
                           "diagnostic":(raw.get("stdout","")+raw.get("stderr",""))[-8192:]}
            if not passed:
                return {"status":"INFRA_ERROR" if stage=="common" else "FAIL","checks":checks,
                        "diagnostics":[checks[stage]["diagnostic"]],"workspace":None}
        return {"status":"PASS","checks":checks,"diagnostics":[],"workspace":remote}

    def invoke(self,transport,remote,data,argv,timeout):
        put=self.rpc(transport,remote,"put",{"files":{"Input.json":base64.b64encode(canonical_bytes(data)).decode()}},10)
        if not put.get("ok"):
            return {"ok":False,"error":"INFRA_ERROR"}
        raw=self.rpc(transport,remote,"command",{"argv":argv},timeout)
        if classify(raw)!="OK":
            return {"ok":False,"error":classify(raw)}
        stdout=raw.get("stdout","")
        if raw.get("stderr") or not stdout.endswith("\n") or stdout.count("\n")!=1:
            return {"ok":False,"error":"PROTOCOL_ERROR"}
        try:
            return parse_json(stdout)
        except (ValueError,TypeError):
            return {"ok":False,"error":"PROTOCOL_ERROR"}

    def reference(self,case):
        return self.invoke(self.reference_transport,self.reference_root,case,["python3","-I","Reference.py"],
                           max(15,self.config.verifier.case_timeout_s))

    def execute(self,remote,case,reference):
        # Deliberately omit source outcome, trace, versions and any oracle cache.
        data={"case_id":case["case_id"],"request":reference["request"],"before":reference["before"]}
        return self.invoke(self.candidate_transport,remote,data,["python3","-I","Driver.py","execute"],self.config.verifier.case_timeout_s)
