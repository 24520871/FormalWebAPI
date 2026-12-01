#!/usr/bin/env bash
# Source this file before running Lake or the harness in a new Bash shell.
formalwebapi_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -x "$formalwebapi_root/.tools/elan/bin/lake" ]]; then
    printf '%s\n' 'Lean is not installed locally. Run: bash harness/setup-lean.sh' >&2
    unset formalwebapi_root
    return 1
fi

export ELAN_HOME="$formalwebapi_root/.tools/elan"
case ":$PATH:" in
    *":$ELAN_HOME/bin:"*) ;;
    *) export PATH="$ELAN_HOME/bin:$PATH" ;;
esac
unset formalwebapi_root
