#!/usr/bin/env bash
set -euo pipefail

echo "[1/4] Installing system dependencies..."

sudo apt-get update
sudo apt-get install -y \
    python3 \
    python3-pip \
    python3-venv \
    git \
    curl \
    build-essential \
    bubblewrap \
    sudo \
    ca-certificates

echo "[2/4] Installing Elan..."

export PATH="$HOME/.elan/bin:$PATH"

if ! command -v elan >/dev/null 2>&1; then
    curl -fsSL \
        https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
        -o /tmp/elan-init.sh

    sh /tmp/elan-init.sh -y --default-toolchain none
fi

echo "[3/4] Installing Lean toolchain..."

TOOLCHAIN="$(tr -d '\r\n' < /tmp/lean-toolchain)"

elan toolchain install "$TOOLCHAIN"
elan default "$TOOLCHAIN"

echo "[4/4] Checking isolation prerequisites..."
bwrap --version
test -f /sys/fs/cgroup/cgroup.controllers

echo "========== Verification =========="

lean --version
lake --version
python3 --version
git --version

echo "Provision completed successfully."
