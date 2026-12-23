#!/usr/bin/env python3
import json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path("/home/seno/FormalWebAPI"); RUN=Path(__file__).resolve().parent
SAMPLES=["blogapi-AlbumController","blogapi-CategoryController","blogapi-CommentController","blogapi-PhotoController","blogapi-PostController","blogapi-TagController","blogapi-TodoController","blogapi-UserController"]
def emit(x):print(json.dumps(x,ensure_ascii=False),flush=True)
progress={"started_at":datetime.now(timezone.utc).isoformat(),"samples":SAMPLES,"completed":[],"results":[]}
for sample in SAMPLES:
    out=RUN/sample
    emit({"stage":"sample_start","sample":sample,"time":datetime.now(timezone.utc).isoformat()})
    cmd=[sys.executable,"-u","-m","harness.translate_wfd","--config","harness/config.qwen4.yaml","--sample",sample,"--repairs","2","--out",str(out)]
    rc=subprocess.run(cmd,cwd=ROOT).returncode
    rows=[json.loads(l) for l in (out/"summary.jsonl").read_text().splitlines() if l.strip()] if (out/"summary.jsonl").exists() else []
    progress["completed"].append(sample)
    progress["results"].append({"sample":sample,"returncode":rc,"handlers":len(rows),"ok":sum(bool(r.get("ok")) for r in rows),"fail":sum(not r.get("ok") for r in rows),"prompt_tokens":sum(r.get("prompt_tokens",0) or 0 for r in rows),"completion_tokens":sum(r.get("completion_tokens",0) or 0 for r in rows),"model_calls":sum(r.get("model_calls",0) or 0 for r in rows)})
    (RUN/"progress.json").write_text(json.dumps(progress,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    emit({"stage":"sample_done","sample":sample,"result":progress["results"][-1]})
progress["finished_at"]=datetime.now(timezone.utc).isoformat()
(RUN/"progress.json").write_text(json.dumps(progress,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
emit({"stage":"done","ok":sum(r["ok"] for r in progress["results"]),"total":42})
