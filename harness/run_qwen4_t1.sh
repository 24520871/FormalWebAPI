#!/usr/bin/env bash
# Run inside the FormalWebAPI sandbox. The key exists only in this process environment.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -t 0 ]]; then
  echo "Run this script in an interactive sbx terminal to enter the API key." >&2
  exit 2
fi
read -r -s -p "Qwen4 API key: " WEBAPI_MODEL_API_KEY
printf '\n'
if [[ -z "$WEBAPI_MODEL_API_KEY" ]]; then
  echo "API key cannot be empty." >&2
  exit 2
fi
export WEBAPI_MODEL_API_KEY

exec /home/agent/formalwebapi-venv/bin/python -m harness agent \
  --config harness/config.qwen4.yaml \
  --task benchmarks/vampi/benchmark_tasks/T1_formalization/task_vampi_001.json \
  --model qwen4-35b-a3b-agx --skill-mode none \
  --request 'Làm T1 update_email từ Python và OpenAPI đã kèm trong prompt. Khi ghi hoặc sửa Candidate.lean, chỉ trả một khối ```lean chứa toàn bộ file; các action khác dùng JSON. Không dùng sorry, admit, axiom hoặc stub. Harness sẽ tự biên dịch sau mỗi lần ghi file; dùng lỗi biên dịch để sửa và chỉ finish khi public behavior check qua.' \
  --max-steps 25 --max-rounds 1 \
  --max-model-retries 2 --max-transport-retries 2
