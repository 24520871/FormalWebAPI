import os
from pathlib import Path

from .interfaces import Budget, Endpoint, Settings


def load_settings(path: Path, *, allow_model_auto: bool = False) -> Settings:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Config must be a YAML mapping")
    unknown = data.keys() - {"endpoint", "budget", "output_dir"}
    if unknown:
        raise ValueError(f"Unknown config fields: {sorted(unknown)}")
    if not isinstance(data.get("endpoint"), dict):
        raise ValueError("Config requires an endpoint mapping")
    if not isinstance(data.get("budget", {}), dict):
        raise ValueError("budget must be a mapping")
    endpoint = dict(data["endpoint"])
    if allow_model_auto and not endpoint.get("model"):
        endpoint["model"] = "auto"
    api_key = endpoint.pop("api_key", None)
    if "api_key" in data["endpoint"] and (
        not isinstance(api_key, str) or not api_key.strip() or "\x00" in api_key
    ):
        raise ValueError("endpoint.api_key must be a nonempty string without null characters")
    settings = Settings(
        endpoint=Endpoint(**endpoint),
        budget=Budget(**data.get("budget", {})),
        output_dir=data.get("output_dir", "results/raw_outputs/harness"),
    )
    # Keep the secret out of Settings, manifests and runtime patch files.
    # Workers inherit this environment variable, including the RQ1 worker.
    if api_key is not None:
        os.environ[settings.endpoint.api_key_env] = api_key
    return settings
