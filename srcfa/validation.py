"""Optional fixture stability validation in the isolated original-source worker."""
from .analyzer.python_ast import analyze
from .budget import Budget, BudgetExhausted
from .executors.sandbox_backend import RealSandboxBackend
from .serialization import canonical_bytes
from .storage.artifacts import ArtifactStore, write_once
from .testing.oracle import ReferenceOracle


def validate_reference(loaded, config):
    analysis = analyze(loaded)
    report = {"schema_version": 1, "task_id": loaded.task.id, "status": "UNSUPPORTED", "assurance": "NONE",
              "reference_stability": "NOT_RUN", "unsupported_features": list(analysis.unsupported_features)}
    if analysis.unsupported_features:
        return report
    store = ArtifactStore.create(config.repository_path(config.output_dir))
    store.snapshot_task(loaded)
    budget = Budget(config.loop)
    try:
        with RealSandboxBackend(store, loaded, analysis, config, budget=budget) as backend:
            oracle = ReferenceOracle(backend)
            results = [oracle.get(case)[0] for case in loaded.fixtures]
        stable = all(result.result.status == "OK" for result in results)
        report.update(status="VALIDATED_REFERENCE_FIXTURES" if stable else "UNSUPPORTED",
                      reference_stability="PASS_ON_FIXTURES" if stable else "UNRESOLVED", fixture_count=len(results),
                      reference_executions=oracle.executions,
                      results=[result.model_dump(mode="json") for result in results])
    except BudgetExhausted:
        report.update(status="BUDGET_EXHAUSTED", reference_stability="UNRESOLVED")
    report["directory"] = str(store.run)
    write_once(store.run, "reference-validation.json", canonical_bytes(report))
    return report
