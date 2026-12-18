# Source this file in an interactive sandbox shell:
#   source harness/activate_qwen4.sh
# The key is exported only to this shell and its children, never written to disk.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "Use: source harness/activate_qwen4.sh" >&2
  exit 2
fi
if [[ ! -t 0 ]]; then
  echo "Open an interactive sbx shell before entering the key." >&2
  return 2
fi

IFS= read -r -s -p "Qwen4 API key (input hidden): " _qwen4_key
printf '\n'
if [[ -z "$_qwen4_key" ]]; then
  echo "Empty key; no change to the current environment." >&2
  unset _qwen4_key
  return 2
fi
export WEBAPI_MODEL_API_KEY="$_qwen4_key"
unset _qwen4_key
_qwen4_venv=/home/agent/formalwebapi-venv/bin
if [[ ! -x "$_qwen4_venv/python" ]]; then
  echo "Key loaded, but the sandbox Python environment was not found at $_qwen4_venv." >&2
  unset _qwen4_venv
  return 2
fi
export PATH="$_qwen4_venv:$PATH"
unset _qwen4_venv
echo "Key loaded in this shell. Run harness with --config harness/config.qwen4.yaml."
