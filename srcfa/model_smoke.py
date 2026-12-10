"""One host-only LLM request; this is connection evidence, never verification."""
from __future__ import annotations

import time

from harness.config import load_settings

from .agents.provider import Message, build_provider, ProviderError
from .budget import Budget, BudgetExhausted
from .config import Config
from .serialization import canonical_bytes
from .storage.artifacts import ArtifactStore, write_once


def model_smoke(config: Config) -> dict:
    if config.endpoint_config is None:
        return {"schema_version": 1, "status": "NOT_CONFIGURED", "assurance": "NONE"}
    settings = load_settings(config.repository_path(config.endpoint_config))
    provider = build_provider(settings.endpoint, config.model_options)
    messages = (Message(role="user", content="Connection check only. Reply with exactly READY."),)
    budget = Budget(config.loop)
    output_cap = settings.budget.max_output_tokens
    # This is a deliberately conservative reservation, distinct from actual usage.
    input_reservation = len(canonical_bytes([m.model_dump() for m in messages])) + 1024
    report = {"schema_version": 1, "status": "NOT_RUN", "requested_model": settings.endpoint.model,
              "revision": config.model_revision,
              "revision_status": "UNPINNED_PROVIDER_ALIAS" if config.model_revision is None else "DECLARED",
              "model_options": config.model_options.model_dump(mode="json"),
              "temperature": config.model_options.temperature, "provider_fallbacks": False,
              "assurance": "NONE"}
    started = time.monotonic()
    try:
        budget.reserve(input_tokens=input_reservation, output_tokens=output_cap)
        completion = provider.complete(messages, max_output_tokens=output_cap,
                                       timeout_s=min(settings.budget.wall_seconds, budget.snapshot()["remaining_wall_s"]))
        report.update(status="PASS", completion=completion.model_dump(mode="json"))
        if completion.usage is None:
            report.update(status="USAGE_UNKNOWN")
        elif completion.usage.input_tokens > input_reservation:
            report.update(status="INPUT_BUDGET_VIOLATION")
        elif completion.content.strip() != "READY":
            report.update(status="UNEXPECTED_RESPONSE")
    except ProviderError as error:
        report.update(status="PROVIDER_ERROR", error_code=error.code, http_status=error.http_status)
    except BudgetExhausted:
        report.update(status="BUDGET_EXHAUSTED")
    report.update(elapsed_s=round(time.monotonic() - started, 3), budget=budget.snapshot())
    store = ArtifactStore.create(config.repository_path(config.output_dir))
    report["directory"] = str(store.run)
    write_once(store.run, "model-smoke.json", canonical_bytes(report))
    return report
