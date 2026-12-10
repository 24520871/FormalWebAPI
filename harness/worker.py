"""One SDK runtime per process. Invoked only by DeepSeekRunner."""
from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path

from .diagnostics import runtime_failure
from .runner import write_json


def main(directory: Path) -> int:
    from deepseek_harness import DeepSeekHarness

    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("controller", {}).get("name") == "react-sdk-native":
        from .verification import run_worker
        return run_worker(directory)
    if "rq1" in manifest:
        from .rq1 import run_worker
        return run_worker(directory)
    endpoint, budget = manifest["settings"]["endpoint"], manifest["settings"]["budget"]
    key = os.environ[endpoint["api_key_env"]]
    logging.basicConfig(level=logging.INFO)

    def redact(text: str) -> str:
        return text.replace(key, "[REDACTED]")

    failure = {}
    with (directory / "events.jsonl").open("w", encoding="utf-8") as events:
        def observe(notification):
            failure.update({name: redact(value) for name, value in runtime_failure(notification.payload).items()})
            events.write(redact(json.dumps({"method": notification.method, "payload": notification.payload}, ensure_ascii=False)) + "\n")
            events.flush()

        try:
            with DeepSeekHarness(
                dsh_home=str(directory / "dsh-home"),
                cwd=str(directory / "workspace"), runtime_cwd=str(directory / "workspace"),
                profile="sdk-minimal", provider="webapi-model", model=endpoint["model"],
                max_tokens=budget["max_output_tokens"],
                reasoning_effort=endpoint.get("reasoning_effort"),
                patches=(str(directory / "runtime.patch.yaml"),),
                initialize_timeout_seconds=min(30.0, budget["wall_seconds"]),
            ) as harness:
                result = harness.run(
                    (directory / "prompt.md").read_text(encoding="utf-8"),
                    session_id=manifest["session_id"], on_notification=observe,
                )
            response = redact(result.final_response)
            (directory / "response.md").write_text(response, encoding="utf-8")
            blocks = re.findall(r"```lean\s*\n(.*?)```", response, flags=re.S)
            # Preserve the agent's actual workspace. Extract the final answer separately.
            if blocks:
                (directory / "submission.lean").write_text(blocks[-1].strip() + "\n", encoding="utf-8")
            write_json(directory / "worker-result.json", {
                "status": "completed" if result.finish_reason == "completed" else "failed",
                "finish_reason": result.finish_reason, "event_count": len(result.events),
                "has_submission": bool(blocks),
                **({"error": response or f"Agent ended with {result.finish_reason}", **failure}
                   if result.finish_reason != "completed" else {}),
            })
            return 0
        except Exception as error:
            print(redact(f"{type(error).__name__}: {error}"), file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
