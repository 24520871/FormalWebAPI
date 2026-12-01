#!/usr/bin/env bash
# Install the repository's pinned Lean toolchain without changing shell profiles.
set -euo pipefail

formalwebapi_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export ELAN_HOME="$formalwebapi_root/.tools/elan"
mkdir -p "$ELAN_HOME"

if [[ ! -x "$ELAN_HOME/bin/elan" ]]; then
    curl --fail --silent --show-error --location --connect-timeout 15 --max-time 120 \
        https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
        --output "$ELAN_HOME/elan-init.sh"
    sh "$ELAN_HOME/elan-init.sh" -y --no-modify-path --default-toolchain none
fi

export PATH="$ELAN_HOME/bin:$PATH"
cd "$formalwebapi_root"
elan toolchain install "$(tr -d '\r\n' < lean-toolchain)"
lean --version
lake --version
printf '%s\n' 'Ready. Run: source harness/env.sh'
