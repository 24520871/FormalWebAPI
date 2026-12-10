"""Guest fixed command selector for VAmPI; never receives model argv or paths."""
import os
import re
import sys

mode=sys.argv[1]
nonce=sys.argv[2] if len(sys.argv)>2 else "0"*32
if not re.fullmatch(r"[0-9a-f]{32}",nonce):
    raise ValueError("invalid nonce")
commands={
    "common":["lean","-o","Common.olean","Common.lean"],
    "term":["lean","--run","TermCheck.lean"],
    "implementation":["lean","-o","Implementation.olean","Implementation.lean"],
    "audit":["lean","--run","CandidateAudit.lean","--","Implementation.lean",nonce,"--declarations","SrcfaVampi.Generated.step"],
    "runner":["lean","-o","Runner.olean","Runner.lean"],
    "execute":["lean","--run","Run.lean"],
}
command=commands[mode]
os.execvpe(command[0],command,{"PATH":"/opt/lean/bin:/usr/bin:/bin","LEAN_PATH":"/work","LANG":"C.UTF-8","HOME":"/tmp"})
