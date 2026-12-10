# Run the VAmPI benchmark with NVIDIA

For the original-source endpoint dataset and ten SRCFA criteria, use
`make srcfa-vampi-setup` then `make srcfa-run`. See the
[SRCFA VAmPI guide](../../docs/srcfa/vampi.md). The commands below describe the
separate legacy five-task protocol, which requires its declared public Lean
context files; they may be absent after removing formal_ground_truth.

Export NVIDIA_API_KEY in the invoking shell, then run from the repository root:

```bash
# Five existing VAmPI seed tasks T1–T5, each with its own session and sandboxes.
make vampi-seed-run

# Source-to-Lean formalization only (T1).
make vampi-formalize

# Select another task explicitly.
make vampi-seed-run VAMPI_TASK=benchmarks/vampi/benchmark_tasks/T4_patch_generation/task_patch_bola_001.json
```

The default preset is configs/vampi/nvidia.yaml: NVIDIA direct endpoint,
mistralai/mistral-large-4-1t-a52b, reasoning effort high, 8192 output tokens per
response and 1800 seconds per task. It uses the existing SDK model adapter and
its sampling settings; SRCFA-specific stream/sampling options are not loaded by
this controller. No API key is stored in the preset.

The five tasks cover formalization, property specification, proof generation,
patch generation and API evolution. They are the existing ground_truth_seed
benchmark set, not all 14 extracted endpoints or a held-out evaluation split.
T1 formalizes user_update_email from the pinned source extraction; it is not
the three-argument pure/access fixture. The exported workspace includes the
task's public source/spec/schema and required Lean context, excluding declared
ground-truth solutions.

The SDK agent reads these inputs, writes Candidate.lean, runs Lean and submits
to the independent evaluator. Rejected submissions return diagnostics for
repair within the same session. Default limits are 40 steps × 3 rounds, with
120 seconds per tool/evaluator command; the task deadline is the overall cap.
T1/T2/T4/T5 may finish as needs_review; only the existing T3 gates can report
verified. These statuses do not establish Python–Lean equivalence for all routes.

TUI is automatic on an interactive terminal. q/Ctrl-C requests normal cleanup.
Use VAMPI_TUI=off for JSON output. Results go to results/raw_outputs/vampi;
override VAMPI_OUTPUT_DIR, VAMPI_CONFIG, VAMPI_MAX_STEPS, VAMPI_MAX_ROUNDS or
VAMPI_CHECK_TIMEOUT as needed. The output path is passed explicitly because
harness verify selects its output directory through the CLI.

```bash
make vampi-seed-run VAMPI_TUI=off VAMPI_MAX_ROUNDS=1
```

make srcfa-run now selects the source-executed SRCFA endpoint adapter using
configs/srcfa/vampi.yaml. This legacy harness config has a different schema;
pointing SRCFA at it or a T1–T5 task JSON is not supported.

See [harness documentation](../../harness/README.md) for sandbox requirements,
native tools, evaluation semantics and artifact formats. Inspect the commands
without starting scoring:

```bash
make -n vampi-seed-run
make -n vampi-formalize
```
