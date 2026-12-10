"""Guest-only fixed command selector; no agent-controlled argv/env/path."""
import os
import re
import sys


def main():
    mode, name, nonce = sys.argv[1:]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("invalid trusted driver arguments")
    commands = {
        "implementation": ["lean", "-o", "Implementation.olean", "Implementation.lean"],
        "audit": ["lean", "--run", "_trusted/CandidateAudit.lean", "--", "Implementation.lean", nonce,
                  "--declarations", "SRCFA.Generated." + name],
        "runner": ["lean", "-o", "Runner.olean", "Runner.lean"],
        "execute": ["lean", "--run", "Run.lean"],
    }
    command = commands[mode]
    os.execvpe(command[0], command, {"PATH": "/opt/lean/bin:/usr/bin:/bin", "LEAN_PATH": "/work",
                                    "LANG": "C.UTF-8", "HOME": "/tmp"})


if __name__ == "__main__":
    main()
