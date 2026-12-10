"""Budgeted translation/repair with immutable rounds and a deterministic gate."""
from __future__ import annotations

from contextlib import ExitStack
import time
import os
from pathlib import Path
import subprocess
import uuid

from pydantic import ValidationError

from harness.config import load_settings
from harness.sandbox_lifecycle import DisposableSandboxes
from harness.progress import ProgressWriter, emit

from .agents.provider import build_provider, ProviderError
from .agents.translator import PROMPT_VERSION, messages
from .analyzer.python_ast import analyze
from .budget import Budget, BudgetExhausted
from .executors.sandbox_backend import RealSandboxBackend
from .executors.templates import lean_files
from .schemas import Candidate, Digest, ImplementationProposal, InputCase, NonnegativeInt, Versioned
from .serialization import canonical_bytes, digest, parse_json, safe_read
from .storage.artifacts import DuplicateCandidate, ensure_once, write_once
from .storage.audit import append_event
from .storage.run import identities, prepare_run
from .testing.corpus import Corpus
from .testing.generator import argument_key, generate_initial, random_cases
from .verifier.reports import Counterexample
from .verifier.selection import select_non_regressing
from .verifier.semantic import SemanticVerifier


class ReservationRecord(Versioned):
    call: NonnegativeInt
    repair_round: NonnegativeInt
    input_tokens: NonnegativeInt
    output_tokens: NonnegativeInt


class Checkpoint(Versioned):
    next_round: NonnegativeInt
    incumbent: Digest | None
    last_candidate: Digest | None
    initial_candidate: Digest | None
    no_progress: NonnegativeInt
    adaptive_complete: bool
    corpus_file: str
    corpus_digest: Digest
    model_calls: NonnegativeInt


def load_candidate(store, candidate_id):
    name = "candidates/" + candidate_id[7:] + "/candidate.json"
    candidate = Candidate.model_validate(parse_json(safe_read(store.run, name)))
    body = safe_read(store.run, candidate.artifact)
    if candidate.candidate_id != candidate_id or digest(body) != candidate.implementation_digest:
        raise ValueError("candidate artifact integrity failure")
    identity = {"schema_version": 1, "task_digest": candidate.task_digest, "source_digest": candidate.source_digest,
                "implementation_digest": candidate.implementation_digest, "toolchain_digest": candidate.toolchain_digest,
                "template_digest": candidate.template_digest}
    if digest(canonical_bytes(identity)) != candidate_id:
        raise ValueError("candidate verification context digest mismatch")
    return candidate, body.decode("utf-8")


def restore_corpus(corpus, saved):
    if set(saved) != {"schema_version", "digest", "fixed", "adaptive", "regression"} or saved["schema_version"] != 1:
        raise ValueError("invalid corpus checkpoint")
    if [c.model_dump(mode="json") for c in corpus.fixed] != saved["fixed"]:
        raise ValueError("fixed suite changed during resume")
    for group in ("adaptive", "regression"):
        for raw in saved[group]:
            corpus.add(InputCase.model_validate(raw), regression=group == "regression")
    if corpus.identity() != saved["digest"]:
        raise ValueError("corpus checkpoint digest mismatch")


def run_translation(loaded, config, *, provider=None, resume: Path | None = None, ui=None):
    """Run translation with a metadata-only progress feed and optional dashboard."""
    with ExitStack() as stack:
        try:
            result = _run_translation(loaded, config, provider=provider, resume=resume, ui=ui, stack=stack)
        except BaseException as error:
            emit("srcfa_end", status="INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "ERROR",
                 reason=type(error).__name__)
            raise
        emit("srcfa_end", status=result["status"], reason=result.get("reason"))
        return result


def _run_translation(loaded, config, *, provider, resume, ui, stack):
    """Production calls default to the real provider and real isolated workers.

    Provider injection is for explicitly labeled unit/E2E tests only. Execution
    always uses RealSandboxBackend; no host or fake execution fallback exists.
    """
    settings = load_settings(config.repository_path(config.endpoint_config)) if config.endpoint_config else None
    store, manifest = prepare_run(loaded, config, settings, resume=resume)
    secret = os.environ.get(settings.endpoint.api_key_env, "") if settings else ""
    stack.enter_context(ProgressWriter(store.run, secrets=(secret,)))
    if ui is not None:
        ui.attach(store.run)
    emit("srcfa_start", task=loaded.task.id, model=settings.endpoint.model if settings else "not configured",
         max_calls=config.loop.max_model_calls,
         remaining_s=max(0, config.loop.wall_timeout_s - (time.time() - manifest["started_at_unix"])),
         resumed=bool(resume))
    analysis = analyze(loaded)
    if not resume:
        write_once(store.run, "analysis.json", canonical_bytes(analysis))
    elif safe_read(store.run, "analysis.json") != canonical_bytes(analysis):
        raise ValueError("source analysis changed")
    elapsed = time.time() - manifest["started_at_unix"]
    ledger = [ReservationRecord.model_validate(parse_json(safe_read(store.run, p.relative_to(store.run).as_posix()))).model_dump()
              for p in sorted((store.run / "calls").glob("*/reservation.json"))]
    budget = Budget.restore(config.loop, ledger, elapsed_s=elapsed) if resume else Budget(config.loop)
    corpus = Corpus(generate_initial(loaded, analysis, config.seed, config.verifier.fixed_dev_cases))
    candidates, bodies, builds, reports, report_paths, history, usages = {}, {}, {}, {}, {}, [], []
    incumbent = last_candidate = initial_candidate = None
    no_progress, next_round, adaptive_complete = 0, 0, False
    checkpoint_serial = len(list((store.run / "checkpoints").glob("state-*.json")))
    if resume:
        checkpoints = sorted((store.run / "checkpoints").glob("state-*.json"))
        if checkpoints:
            state = Checkpoint.model_validate(parse_json(safe_read(store.run, checkpoints[-1].relative_to(store.run).as_posix())))
            if state.model_calls > len(ledger):
                raise ValueError("checkpoint refers to missing charged model reservations")
            restore_corpus(corpus, parse_json(safe_read(store.run, state.corpus_file)))
            if corpus.identity() != state.corpus_digest:
                raise ValueError("checkpoint references a different corpus")
            incumbent, last_candidate, initial_candidate = state.incumbent, state.last_candidate, state.initial_candidate
            no_progress, adaptive_complete, next_round = state.no_progress, state.adaptive_complete, state.next_round
        next_round = max(next_round, max((r["repair_round"] + 1 for r in ledger), default=0))
        if (store.run / "sandbox-lifecycle.json").exists():
            old = DisposableSandboxes.restore(store.run)
            errors = old.close()
            if errors:
                raise RuntimeError("cannot resume before owned sandbox cleanup completes")
            write_once(store.run, "lifecycle/previous-" + uuid.uuid4().hex + ".json", canonical_bytes(old.state))
        append_event(store.run, "RESUME", task_digest=loaded.task_digest)
        for identity in {incumbent, last_candidate, initial_candidate} - {None}:
            candidates[identity], bodies[identity] = load_candidate(store, identity)
        for path in sorted((store.run / "calls").glob("*/completion.json")):
            usages.append(parse_json(safe_read(store.run, path.relative_to(store.run).as_posix())).get("usage"))
    terminal, reason, verifier = "BUDGET_EXHAUSTED", None, None
    provider_error = None
    frozen_bytes = frozen_record = None
    initial_fixed = (parse_json(safe_read(store.run, "initial-fixed.json"))
                     if resume and (store.run / "initial-fixed.json").exists() else None)

    def event(name):
        append_event(store.run, name, task_digest=loaded.task_digest)
        emit("srcfa_stage", stage=name)

    def checkpoint(round_index):
        nonlocal checkpoint_serial
        checkpoint_serial += 1
        name = f"checkpoints/corpus-{checkpoint_serial:06d}.json"
        write_once(store.run, name, canonical_bytes(corpus.manifest()))
        state = Checkpoint(schema_version=1, next_round=round_index + 1, incumbent=incumbent, last_candidate=last_candidate,
                           initial_candidate=initial_candidate, no_progress=no_progress, adaptive_complete=adaptive_complete,
                           corpus_file=name, corpus_digest=corpus.identity(), model_calls=budget.calls)
        sha = write_once(store.run, f"checkpoints/state-{checkpoint_serial:06d}.json", canonical_bytes(state))
        append_event(store.run, "CHECKPOINT", task_digest=loaded.task_digest, evidence_digest=sha)

    def save_report(identity, report):
        name = "reports/" + identity[7:] + "/" + uuid.uuid4().hex + ".json"
        sha = write_once(store.run, name, canonical_bytes(report))
        append_event(store.run, "VERIFICATION_REPORT", task_digest=loaded.task_digest, evidence_digest=sha)
        reports[identity], report_paths[identity] = report, name

    def pool(identities_to_check, *, shrink_identity=None):
        old_digest = corpus.identity()
        for identity in identities_to_check:
            report = verifier.evaluate(candidates[identity], builds[identity], corpus, adaptive_complete=adaptive_complete,
                                       shrink=identity == shrink_identity)
            save_report(identity, report)
            for witness in report.counterexamples:
                corpus.add(witness.input, regression=True)
        # Every contender must have evidence on exactly the same union of cases.
        if corpus.identity() != old_digest:
            for identity in identities_to_check:
                save_report(identity, verifier.evaluate(candidates[identity], builds[identity], corpus, adaptive_complete=adaptive_complete))

    def blocked(identity):
        report = reports[identity]
        if report.status == "INFRA_ERROR":
            return "INFRA_ERROR", "WORKER_INFRASTRUCTURE"
        if any(c.reference.result.status != "OK" for c in report.cases):
            return "UNSUPPORTED", "SOURCE_UNRESOLVED"
        return None

    try:
        if analysis.unsupported_features:
            terminal, reason = "UNSUPPORTED", "SOURCE_FEATURES"
        elif settings is None and provider is None:
            terminal, reason = "UNSUPPORTED", "LLM_NOT_CONFIGURED"
        else:
            provider = provider or build_provider(settings.endpoint, config.model_options)
            output_cap = settings.budget.max_output_tokens if settings else 4096
            context_limit = settings.endpoint.context_window if settings else 32768
            event("ANALYZE")
            with RealSandboxBackend(store, loaded, analysis, config, budget=budget) as backend:
                verifier = SemanticVerifier(backend)
                if resume:
                    for path in sorted((store.run / "counterexamples").glob("*.json")):
                        item = Counterexample.model_validate(parse_json(safe_read(store.run, path.relative_to(store.run).as_posix())))
                        verifier.counterexamples[item.id] = item
                    for identity in {incumbent, last_candidate} - {None}:
                        builds[identity] = backend.build(bodies[identity])
                    if incumbent:
                        pool([incumbent])
                        if reports[incumbent].status == "ACCEPTED_EMPIRICAL":
                            terminal = "ACCEPTED_EMPIRICAL"
                for round_index in range(next_round, config.loop.max_repair_rounds + 1):
                    if terminal == "ACCEPTED_EMPIRICAL":
                        break
                    feedback_id = incumbent or last_candidate
                    request_messages = messages(loaded, analysis, base_candidate_id=feedback_id,
                                               body=bodies.get(feedback_id), report=reports.get(feedback_id), history=history,
                                               feedback_limit=config.verifier.max_counterexamples_per_feedback)
                    reserved_input = len(canonical_bytes([m.model_dump() for m in request_messages])) + 1024
                    if reserved_input + output_cap > context_limit:
                        raise BudgetExhausted("immutable source/interface exceed configured context budget")
                    ticket = budget.reserve(input_tokens=reserved_input, output_tokens=output_cap, repair_round=round_index)
                    call_root = f"calls/{ticket.call:06d}"
                    reservation_sha = write_once(store.run, call_root + "/reservation.json", canonical_bytes(ReservationRecord(schema_version=1, **ticket.__dict__)))
                    append_event(store.run, "MODEL_RESERVED", task_digest=loaded.task_digest, evidence_digest=reservation_sha)
                    write_once(store.run, call_root + "/prompt.json", canonical_bytes([m.model_dump() for m in request_messages]))
                    event("TRANSLATE" if round_index == 0 else "REPAIR")
                    timeout = min(settings.budget.wall_seconds if settings else config.loop.wall_timeout_s, budget.snapshot()["remaining_wall_s"])
                    emit("srcfa_llm_request", call=ticket.call, round=round_index, max_calls=config.loop.max_model_calls,
                         output_cap=output_cap, timeout_s=timeout)
                    completion = provider.complete(request_messages, max_output_tokens=output_cap, timeout_s=timeout)
                    emit("srcfa_llm_complete", call=ticket.call, usage=completion.usage.model_dump() if completion.usage else None)
                    write_once(store.run, call_root + "/completion.json", canonical_bytes(completion))
                    usages.append(completion.usage.model_dump() if completion.usage else None)
                    if completion.usage is None:
                        raise ProviderError("USAGE_UNKNOWN")
                    if completion.usage.input_tokens > reserved_input or completion.usage.output_tokens > output_cap:
                        raise ProviderError("TOKEN_BUDGET_VIOLATION")
                    if budget.snapshot()["remaining_wall_s"] <= 0:
                        raise BudgetExhausted("provider exceeded the wall deadline")
                    try:
                        proposal = ImplementationProposal.model_validate(parse_json(completion.content, limit=131072))
                        if proposal.base_candidate_id != feedback_id:
                            raise ValueError("proposal parent differs from the requested base")
                        candidate = store.add_candidate(proposal, loaded=loaded, toolchain_digest=manifest["identity"]["toolchain_digest"],
                                                       template_digest=manifest["identity"]["template_digest"],
                                                       model_revision=config.model_revision or "UNPINNED_PROVIDER_ALIAS",
                                                       prompt_version=PROMPT_VERSION, iteration=round_index)
                    except (ValueError, ValidationError, DuplicateCandidate):
                        emit("srcfa_notice", message="Invalid or duplicate proposal; preparing repair feedback")
                        history.append("INVALID_OR_DUPLICATE_PROPOSAL: return one expression proposal with the exact requested base ID")
                        no_progress += 1
                        checkpoint(round_index)
                        if no_progress >= config.loop.max_no_progress_rounds:
                            terminal, reason = "NO_PROGRESS", "INVALID_OR_DUPLICATE_PROPOSALS"
                            break
                        continue
                    identity = candidate.candidate_id
                    candidates[identity], bodies[identity] = candidate, proposal.lean_body
                    last_candidate = identity
                    if initial_candidate is None:
                        initial_candidate = identity
                    event("POLICY_CHECK")
                    builds[identity] = backend.build(proposal.lean_body)
                    event("SEMANTIC_CHECK")
                    contenders = list(dict.fromkeys([i for i in (incumbent, identity) if i]))
                    pool(contenders, shrink_identity=identity)
                    if initial_fixed is None and identity == initial_candidate:
                        initial_fixed = fixed_metrics(reports[identity], corpus)
                        write_once(store.run, "initial-fixed.json", canonical_bytes(initial_fixed))
                    failure = blocked(identity)
                    if failure:
                        terminal, reason = failure
                        checkpoint(round_index)
                        break
                    previous = incumbent
                    incumbent, selection = select_non_regressing(incumbent, identity, reports, bodies)
                    emit("srcfa_selection", decision=selection)
                    history.append(selection)
                    event("SELECT")
                    if incumbent and reports[incumbent].status == "DEV_PASS":
                        event("ADAPTIVE_SEARCH")
                        adaptive = random_cases(loaded, config.seed + 1_000_003, config.verifier.adaptive_case_budget,
                                                {argument_key(c) for c in corpus.cases()})
                        finite_boolean_domain = all(t == "Bool" for t in loaded.task.interface.input_types)
                        finite_complete = finite_boolean_domain and len(corpus.cases()) + len(adaptive) == 2 ** len(loaded.task.interface.input_types)
                        if len(adaptive) < config.verifier.adaptive_case_budget and not finite_complete:
                            terminal, reason = "UNSUPPORTED", "ADAPTIVE_GENERATION_INCOMPLETE"
                            checkpoint(round_index)
                            break
                        ensure_once(store.run, "adaptive-plan.json", canonical_bytes({"schema_version": 1,
                                   "requested_budget": config.verifier.adaptive_case_budget, "generated": len(adaptive),
                                   "finite_boolean_domain_exhausted": finite_complete,
                                   "seed": config.seed + 1_000_003}))
                        for case in adaptive:
                            corpus.add(case, regression=False)
                        adaptive_complete = True
                        pool(contenders)
                        incumbent, selection = select_non_regressing(incumbent, identity, reports, bodies)
                        history.append(selection)
                    if incumbent and blocked(incumbent):
                        terminal, reason = blocked(incumbent)
                        checkpoint(round_index)
                        break
                    no_progress = 0 if incumbent != previous else no_progress + 1
                    checkpoint(round_index)
                    if incumbent and reports[incumbent].status == "ACCEPTED_EMPIRICAL":
                        terminal = "ACCEPTED_EMPIRICAL"
                        break
                    if no_progress >= config.loop.max_no_progress_rounds:
                        terminal, reason = "NO_PROGRESS", "NON_REGRESSING_SEARCH_STALLED"
                        break
                if terminal == "ACCEPTED_EMPIRICAL":
                    if budget.snapshot()["remaining_wall_s"] <= 0:
                        raise BudgetExhausted("freeze requires remaining wall budget")
                    if identities(loaded, config, settings) != manifest["identity"]:
                        raise ValueError("trusted run inputs changed before freeze")
                    store.verify_task(loaded)
                    artifact = safe_read(store.run, candidates[incumbent].artifact)
                    if digest(artifact) != candidates[incumbent].implementation_digest:
                        raise ValueError("accepted implementation payload changed")
                    generated = lean_files(artifact.decode("utf-8"), loaded.task.interface)["Implementation.lean"]
                    implementation_digest = digest(generated)
                    frozen_bytes = generated
                    frozen_record = {"schema_version": 1, "candidate_id": incumbent,
                               "implementation_digest": implementation_digest, "payload_digest": digest(artifact),
                               "identity": manifest["identity"], "corpus_digest": corpus.identity(), "report": report_paths[incumbent]}
                    frozen_root = "frozen/" + implementation_digest[7:]
                    ensure_once(store.run, frozen_root + "/Implementation.lean", generated)
                    write_once(store.run, frozen_root + "/" + uuid.uuid4().hex + ".json", canonical_bytes(frozen_record))
                    event("FREEZE")
    except KeyboardInterrupt:
        event("INTERRUPTED")
        return {"schema_version": 1, "status": "INTERRUPTED", "directory": str(store.run), "assurance": "NONE", "formal": "NOT_RUN"}
    except BudgetExhausted:
        terminal, reason = "BUDGET_EXHAUSTED", "CALL_TOKEN_ROUND_OR_WALL_LIMIT"
    except ProviderError as error:
        terminal, reason = "INFRA_ERROR", "PROVIDER_" + error.code
        provider_error = {"code": error.code, "http_status": error.http_status}
        write_once(store.run, "provider-error.json", canonical_bytes({"schema_version": 1, **provider_error}))
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        terminal, reason = "INFRA_ERROR", type(error).__name__
        diagnostic = str(error)[:8192]
        for name in ("OPENROUTER_API_KEY", settings.endpoint.api_key_env if settings else "OPENROUTER_API_KEY"):
            secret = os.environ.get(name)
            if secret:
                diagnostic = diagnostic.replace(secret, "[REDACTED]")
        write_once(store.run, "infrastructure-error.json", canonical_bytes({"schema_version": 1, "type": type(error).__name__, "message": diagnostic}))
    except (ValueError, TypeError, ValidationError) as error:
        terminal, reason = "INVALID", type(error).__name__
    result = {"schema_version": 1, "status": terminal, "reason": reason, "provider_error": provider_error, "directory": str(store.run),
              "best_candidate_id": incumbent, "initial_candidate_id": initial_candidate,
              "assurance": "EMPIRICAL" if terminal == "ACCEPTED_EMPIRICAL" else "NONE", "formal": "NOT_RUN",
              "model": "CONFIGURED" if settings or provider else "NOT_CONFIGURED", "budget": budget.snapshot()}
    publication = "publication-" + uuid.uuid4().hex
    write_once(store.run, publication + "/corpus_manifest.json", canonical_bytes(corpus.manifest()))
    write_once(store.run, publication + "/counterexamples.jsonl", b"".join(canonical_bytes(c) + b"\n" for c in verifier.counterexamples.values()) if verifier else b"")
    write_once(store.run, publication + "/translation.json", canonical_bytes(result))
    write_once(store.run, publication + "/proof.json", canonical_bytes({"schema_version": 1, "status": "NOT_RUN", "reason": "M5 proof phase is separate"}))
    known_usage = len(usages) == budget.calls and all(u is not None for u in usages)
    metrics = {"schema_version": 1, "model_calls": budget.calls, "repair_rounds": budget.repair_round,
               "input_tokens": sum(u["input_tokens"] for u in usages) if known_usage else None,
               "output_tokens": sum(u["output_tokens"] for u in usages) if known_usage else None,
               "worker_build_attempts": len(builds), "reference_executions": verifier.oracle.executions if verifier else 0,
               "reference_cache_hits": verifier.oracle.cache_hits if verifier else 0,
               "target_executions": verifier.target_executions if verifier else 0,
               "initial_fixed": initial_fixed, "final_fixed": fixed_metrics(reports[incumbent], corpus) if incumbent in reports else None,
               "heldout": "NOT_RUN"}
    write_once(store.run, publication + "/metrics.json", canonical_bytes(metrics))
    write_once(store.run, publication + "/limitations.json", canonical_bytes({"schema_version": 1, "items": list(reports[incumbent].limitations) if incumbent in reports else list(analysis.unsupported_features)}))
    if terminal == "ACCEPTED_EMPIRICAL":
        write_once(store.run, publication + "/Implementation.lean", frozen_bytes)
        write_once(store.run, publication + "/frozen.json", canonical_bytes(frozen_record))
    if (store.run / "final").exists():
        raise ValueError("final publication already exists")
    os.rename(store.run / publication, store.run / "final")
    directory_fd = os.open(store.run, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    event("REPORT")
    return result


def fixed_metrics(report, corpus):
    fixed = {argument_key(c) for c in corpus.fixed}
    executed = sum(argument_key(c.input) in fixed for c in report.cases)
    return {"planned": len(fixed), "executed": executed, "not_run": len(fixed) - executed,
            "matched": sum(argument_key(c.input) in fixed and c.comparison == "MATCH" for c in report.cases),
            "unresolved": sum(argument_key(c.input) in fixed and c.comparison not in ("MATCH", "RETURN_MISMATCH", "TYPE_MISMATCH") for c in report.cases)}
