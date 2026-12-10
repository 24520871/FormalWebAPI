PYTHON ?= .venv/bin/python
VERSION := v1.0.0
DIR := sandbox/templates
TEMPLATE := $(DIR)/formalwebapi-$(VERSION).tar
SRCFA_TASK ?=
SRCFA_CONFIG ?= configs/srcfa/vampi.yaml
SRCFA_TUI ?= auto
SRCFA_ENDPOINT ?=
VAMPI_CONFIG ?= configs/vampi/nvidia.yaml
VAMPI_TASK ?= all
VAMPI_TUI ?= auto
VAMPI_OUTPUT_DIR ?= results/raw_outputs/vampi
VAMPI_MAX_STEPS ?= 40
VAMPI_MAX_ROUNDS ?= 3
VAMPI_CHECK_TIMEOUT ?= 120
VAMPI_TASK_ARGS = $(if $(filter all,$(VAMPI_TASK)),--all-tasks,--task $(VAMPI_TASK))

.PHONY: setup verify test integration-test status srcfa-test srcfa-doctor srcfa-validate srcfa-ingest srcfa-model-smoke srcfa-run srcfa-reference srcfa-integration-test vampi-run vampi-seed-run vampi-formalize srcfa-vampi-setup srcfa-vampi-test

# Only load the pinned image; verify owns all disposable sandbox instances.
setup:
	cd $(DIR) && sha256sum -c formalwebapi-$(VERSION).tar.sha256
	sbx template load $(TEMPLATE)

verify:
	$(PYTHON) -m harness verify --all-tasks --config harness/config.yaml

# Source-executed endpoint dataset with SRCFA metrics (the default SRCFA preset).
vampi-run:
	$(MAKE) srcfa-run SRCFA_CONFIG=configs/srcfa/vampi.yaml

# Existing five seed tasks, kept separate from the endpoint dataset.
vampi-seed-run:
	$(PYTHON) -m harness verify $(VAMPI_TASK_ARGS) --config $(VAMPI_CONFIG) --output-dir $(VAMPI_OUTPUT_DIR) --max-steps $(VAMPI_MAX_STEPS) --max-rounds $(VAMPI_MAX_ROUNDS) --check-timeout $(VAMPI_CHECK_TIMEOUT) --tui $(VAMPI_TUI)

# T1 translates the extracted VAmPI handler into a Lean model.
vampi-formalize:
	$(MAKE) vampi-seed-run VAMPI_TASK=benchmarks/vampi/benchmark_tasks/T1_formalization/task_vampi_001.json

test:
	$(PYTHON) -m unittest discover -s harness/tests -v
	$(PYTHON) -m unittest discover -s srcfa/tests -v

srcfa-test:
	$(PYTHON) -m unittest discover -s srcfa/tests -v

srcfa-doctor:
	$(PYTHON) -m harness srcfa doctor --config configs/srcfa/dev.yaml --probe-sandbox

srcfa-validate:
	$(PYTHON) -m harness srcfa validate-task --task benchmarks/pure/access/task.yaml

srcfa-ingest:
	$(PYTHON) -m harness srcfa ingest --task benchmarks/pure/access/task.yaml --config configs/srcfa/dev.yaml

srcfa-model-smoke:
	$(PYTHON) -m harness srcfa model-smoke --config $(SRCFA_CONFIG)

srcfa-run:
	$(PYTHON) -m harness srcfa run $(if $(SRCFA_TASK),--task $(SRCFA_TASK)) $(if $(SRCFA_ENDPOINT),--endpoint $(SRCFA_ENDPOINT)) --config $(SRCFA_CONFIG) --tui $(SRCFA_TUI)

srcfa-vampi-setup:
	$(PYTHON) -m srcfa.vampi.prepare_runtime

srcfa-vampi-test:
	RUN_SRCFA_VAMPI_INTEGRATION=1 $(PYTHON) -m unittest srcfa.tests.test_vampi_integration -v

srcfa-reference:
	$(PYTHON) -m harness srcfa validate-task --reference --task $(if $(SRCFA_TASK),$(SRCFA_TASK),benchmarks/pure/access/task.yaml) --config configs/srcfa/dev.yaml

# Run sequentially: each test owns two 2-GiB offline sandboxes.
srcfa-integration-test:
	RUN_SRCFA_INTEGRATION=1 $(PYTHON) -m unittest srcfa.tests.test_execution_integration srcfa.tests.test_semantic_integration srcfa.tests.test_loop_integration -v

integration-test:
	RUN_DSH_INTEGRATION=1 RUN_SBX_INTEGRATION=1 $(PYTHON) -m unittest harness.tests.test_verification.VerificationCLIIntegrationTests harness.tests.test_verification.SandboxEvaluationIntegrationTests harness.tests.test_sandbox_security.SandboxAbuseIntegrationTests -v

status:
	sbx ls
