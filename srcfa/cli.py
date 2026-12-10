"""SRCFA entrypoint. Static validation is explicitly separate from execution."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

from pydantic import ValidationError
import yaml

from .config import ROOT, load_config
from .serialization import canonical_bytes, digest, safe_read
from .storage.artifacts import ArtifactStore, write_once
from .storage.audit import append_event
from .tasks import load_task


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    doctor_parser = commands.add_parser("doctor", help="Check pins and optionally real isolated Lean; no model calls")
    doctor_parser.add_argument("--config", type=Path, default=ROOT / "configs/srcfa/dev.yaml")
    doctor_parser.add_argument("--probe-sandbox", action="store_true", help="Create disposable offline sandboxes and compile a real Lean probe")
    smoke = commands.add_parser("model-smoke", help="One host-only model connection check; no code execution or verification")
    smoke.add_argument("--config", type=Path, default=ROOT / "configs/srcfa/nvidia.yaml")
    validate = commands.add_parser("validate-task", help="Validate schema, files, fixture IDs and domain without executing source")
    validate.add_argument("--task", type=Path, required=True)
    validate.add_argument("--reference", action="store_true", help="Replay public fixtures twice in a real isolated Python worker; no model")
    validate.add_argument("--config", type=Path, default=ROOT / "configs/srcfa/dev.yaml")
    ingest = commands.add_parser("ingest", help="Create immutable host-only task snapshot; no model or reference execution")
    ingest.add_argument("--task", type=Path, required=True)
    ingest.add_argument("--config", type=Path, default=ROOT / "configs/srcfa/dev.yaml")
    run = commands.add_parser("run", help="Run real isolated translation, semantic verification and bounded LLM repair")
    run.add_argument("--task", type=Path, help="Scalar task manifest; VAmPI endpoint selection is configured in vampi.endpoints")
    run.add_argument("--endpoint", action="append", default=[], help="Select a VAmPI endpoint; repeatable, defaults to configured selection/all")
    run.add_argument("--config", type=Path, default=ROOT / "configs/srcfa/dev.yaml")
    run.add_argument("--resume", type=Path, help="Continue an interrupted run only when all immutable identities match")
    run.add_argument("--tui", choices=("auto", "on", "off"), default="off",
                     help="Live dashboard on a terminal, progress lines otherwise; off keeps JSON-only output")
    replay = commands.add_parser("replay", help="Replay a saved confirmed counterexample with real isolated runtimes")
    replay.add_argument("--run", type=Path, required=True)
    replay.add_argument("--counterexample-id", required=True)
    score = commands.add_parser("score", help="Read a completed VAmPI dataset score artifact without executing code or calling a model")
    score.add_argument("--run", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "score":
            report = parse_json(safe_read(args.run, "final/scores.json"))
            code = 0
        elif args.command == "run" and load_config(args.config).dataset == "vampi":
            if args.task is not None or args.resume is not None:
                raise ValueError("VAmPI uses configured endpoint selection; scalar --task and --resume are not supported")
            from .vampi.runner import run_dataset
            from .tui import SrcfaUI
            config = load_config(args.config)
            if args.endpoint:
                from .config import Config
                data = config.model_dump(mode="json")
                data["vampi"]["endpoints"] = args.endpoint
                config = Config.model_validate(data)
            with SrcfaUI(args.tui) as ui:
                report = run_dataset(config, ui=ui)
            code = 130 if report["status"] == "INTERRUPTED" else 3 if report["status"] in {"COMPLETED_WITH_ERRORS","INCOMPLETE"} else 0
        elif args.command == "model-smoke":
            from .model_smoke import model_smoke
            report = model_smoke(load_config(args.config))
            code = 0 if report["status"] == "PASS" else 3
        elif args.command == "replay":
            from .replay import replay_counterexample
            report = replay_counterexample(args.run, args.counterexample_id)
            code = 0 if report["status"] == "CONFIRMED" else 4
        elif args.command == "doctor":
            from .doctor import doctor
            report = doctor(load_config(args.config), probe_sandbox=args.probe_sandbox)
            code = 0 if report["status"] == "READY_FOR_TRANSLATION" else 3
        else:
            if args.command == "run" and args.task is None:
                raise ValueError("scalar SRCFA runs require --task; use the VAmPI dataset preset for endpoint runs")
            if args.command == "run" and args.endpoint:
                raise ValueError("--endpoint is only supported by the VAmPI dataset preset")
            loaded = load_task(args.task)
            report = {"schema_version": 1, "status": "VALIDATED_STATIC", "task_id": loaded.task.id,
                      "task_digest": loaded.task_digest, "source_digest": loaded.source_digest,
                      "fixture_digest": loaded.fixture_digest, "fixture_count": len(loaded.fixtures),
                      "reference_stability": "NOT_RUN", "assurance": "NONE"}
            code = 0
            if args.command == "validate-task" and args.reference:
                from .validation import validate_reference
                report = validate_reference(loaded, load_config(args.config))
                code = 0 if report["status"] == "VALIDATED_REFERENCE_FIXTURES" else 4
            if args.command != "validate-task":
                config = load_config(args.config)
                if args.command == "run":
                    from .orchestrator import run_translation
                    from .tui import SrcfaUI
                    with SrcfaUI(args.tui) as ui:
                        report = run_translation(loaded, config, resume=args.resume, ui=ui)
                    code = (0 if report["status"] == "ACCEPTED_EMPIRICAL" else 130 if report["status"] == "INTERRUPTED" else
                            3 if report["status"] == "INFRA_ERROR" else 2 if report["status"] == "INVALID" else 4)
                else:
                    lock_path = config.repository_path(config.runtime_lock)
                    from harness.sandbox_lifecycle import runtime_lock
                    lock = runtime_lock(lock_path)
                    store = ArtifactStore.create(config.repository_path(config.output_dir))
                    store.snapshot_task(loaded)
                    toolchain_files = {name: safe_read(ROOT, name) for name in ("lean-toolchain", "lakefile.lean", "lake-manifest.json")}
                    for name, data in toolchain_files.items():
                        write_once(store.run, "toolchain/" + name, data)
                    write_once(store.run, "toolchain/runtime-lock.json", canonical_bytes(lock))
                    manifest = {"schema_version": 1, "run_id": store.run.name, "task_digest": loaded.task_digest,
                                "source_digest": loaded.source_digest, "fixture_digest": loaded.fixture_digest,
                                "config": config.model_dump(mode="json"), "config_digest": digest(canonical_bytes(config)),
                                "toolchain_digest": digest(canonical_bytes({name: digest(data) for name, data in toolchain_files.items()})),
                                "runtime_lock_digest": digest(canonical_bytes(lock)), "status": "INGESTED",
                                "assurance": "NONE"}
                    manifest_digest = write_once(store.run, "manifest.json", canonical_bytes(manifest))
                    append_event(store.run, "TASK_INGESTED", task_digest=loaded.task_digest, evidence_digest=manifest_digest)
                    report.update(status="INGESTED", directory=str(store.run))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return code
    except ValidationError as error:
        # Pydantic's default error text echoes inputs; boundary diagnostics must not.
        errors = [{"path": list(item["loc"]), "code": item["type"]} for item in error.errors(include_input=False)]
        print(json.dumps({"schema_version": 1, "status": "INVALID", "errors": errors}), file=sys.stderr)
        return 2
    except (ValueError, TypeError, RecursionError, yaml.YAMLError) as error:
        print(json.dumps({"schema_version": 1, "status": "INVALID", "error": type(error).__name__}), file=sys.stderr)
        return 2
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"schema_version": 1, "status": "INFRA_ERROR", "error": type(error).__name__}), file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print(json.dumps({"schema_version": 1, "status": "INTERRUPTED"}), file=sys.stderr)
        return 130
