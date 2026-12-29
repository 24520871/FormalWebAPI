#!/usr/bin/env bash
# One run of the T1 methods on VAmPI with one model, at most 5 model calls per endpoint (Direct Generation: 1).
# usage (repo root): bash harness/run_t1.sh <config.yaml> <name> [--only home,user_me]
#   METHODS="direct repeated" selects methods. Output: results/raw_outputs/t1/<name>/<time>/<method>/
# Direct Generation and Compiler Feedback are scored on the dev cases afterwards (dev_report.json).
set -uo pipefail
config=$1 name=$2; shift 2
out=results/raw_outputs/t1/$name/$(date +%Y%m%d-%H%M%S)
diff=benchmarks/vampi/verification/differential
export PYTHONUTF8=1
mkdir -p "$out"
score() {   # exit code 1 only means that some endpoint fails a case
    benchmarks/vampi/.venv/bin/python $diff/run.py --inputs $diff/inputs/dev/fuzz.jsonl \
        --impl-dir "$out/$1" --out "$out/$1/dev_report.json" "${@:2}"
}
for method in ${METHODS:-direct compiler semantic repeated}; do
    echo "##### $method"
    case $method in
        direct)   python -m harness.translate --config "$config" --repairs 0 --out "$out/direct" "$@" && score direct "$@" ;;
        compiler) python -m harness.translate --config "$config" --repairs 4 --out "$out/compiler" "$@" && score compiler "$@" ;;
        semantic) python -m harness.verify --config "$config" --max-calls 5 --out "$out/semantic" "$@" ;;
        repeated) python -m harness.repeat --config "$config" --k 5 --out "$out/repeated" "$@" ;;
        *) echo "unknown method: $method"; exit 2 ;;
    esac 2>&1 | tee "$out/$method.log"
done
echo "output: $out"
if grep -rlE '"request_error": "' "$out" --include=log.json; then
    echo "WARNING: the model calls above got no answer; those endpoints are not failed translations, run them again"
fi
