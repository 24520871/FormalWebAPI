"""Export public task inputs and their source dependencies, excluding solutions."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FIELDS = (
    "task_id", "task_type", "name", "endpoint", "inputs", "expected_output",
    "natural_language_requirement", "version_note", "lean_toolchain", "upstream_commit",
)


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def inside(base: Path, relative: str) -> Path:
    path = (base / relative).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError(f"Task input escapes benchmark directory: {relative}")
    return path


def load_task(path: Path) -> tuple[dict, Path]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("task_id", "task_type", "path_base", "inputs", "expected_output"):
        if not data.get(key):
            raise ValueError(f"Task is missing {key}")
    base = inside(ROOT, data["path_base"])
    if not isinstance(data["inputs"], dict) or not all(isinstance(v, str) for v in data["inputs"].values()):
        raise ValueError("Task inputs must map names to relative file paths")
    public = {key: data[key] for key in PUBLIC_FIELDS if key in data}
    return public, base


def export_inputs(task: dict, base: Path, workspace: Path) -> dict[str, str]:
    pending = list(task["inputs"].values())
    hashes: dict[str, str] = {}
    while pending:
        relative = pending.pop(0)
        if relative in hashes:
            continue
        source = inside(base, relative)
        # Translation-batch tasks may read the shared public type library,
        # never an endpoint implementation or reference solution.
        is_shared_common = (task["task_id"].startswith("T1_translate_")
                            and relative.startswith("formal_ground_truth/VampiFormal/Common/")
                            and source.suffix == ".lean")
        if task["task_type"] == "T1_formalization" and source.suffix == ".lean" and not is_shared_common:
            raise ValueError(f"T1 cannot import pre-existing Lean models: {relative}")
        if source.suffix == ".lean" and (
            source.name in {"Proofs.lean", "Fixtures.lean", "Validation.lean", "VampiFormal.lean"}
        ):
            raise ValueError(f"Reference solution cannot be a candidate input: {relative}")
        content = source.read_bytes()
        destination = workspace / source.relative_to(base)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        hashes[relative] = digest(content)
        if source.suffix == ".lean":
            for line in content.decode("utf-8").splitlines():
                if line.startswith("import "):
                    for module in line.removeprefix("import ").split("--")[0].split():
                        if module.startswith("VampiFormal."):
                            pending.append("formal_ground_truth/" + module.replace(".", "/") + ".lean")
                        elif module == "VampiFormal":
                            raise ValueError("Root VampiFormal import exposes reference answers")
        if source.name == "provenance.json":
            pending.extend(json.loads(content).get("dependencies", []))
    for name in ("lean-toolchain", "lake-manifest.json"):
        shutil.copyfile(ROOT / name, workspace / name)
        hashes[name] = digest((workspace / name).read_bytes())
    if task["task_type"] == "T5_api_evolution":
        # Make the supplied V1 contract importable by the candidate. This is
        # a copy of public task input, not a reference proof or V2 property.
        relative = "formal_ground_truth/VampiFormal/Evolution/EmailV1Contract.lean"
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(inside(base, task["inputs"]["original_spec"]).read_bytes())
        hashes[relative] = digest(path.read_bytes())
    # Deliberately omit root .lake caches and the aggregate VampiFormal module.
    lakefile = ('import Lake\nopen Lake DSL\npackage «webapi-lean-bench»\n'
                if task["task_type"] == "T1_formalization" else
                'import Lake\nopen Lake DSL\npackage «webapi-lean-bench»\n'
                '@[default_target]\nlean_lib VampiFormal where\n'
                '  srcDir := "formal_ground_truth"\n'
                '  globs := #[.submodules `VampiFormal]\n')
    (workspace / "lakefile.lean").write_text(lakefile, encoding="utf-8")
    hashes["lakefile.lean"] = digest((workspace / "lakefile.lean").read_bytes())
    return hashes


def task_prompt(task: dict, skills: list[dict]) -> str:
    prompt = (
        "You are working on a Web API → Lean 4 benchmark task.\n"
        "Read task.json and the input files listed there, including their dependencies.\n"
        "Use the bash tool for shell commands and reading/writing text files. "
        'For example: bash({"command":"cat task.json"}). '
        "cat, sed, ls, and lake are shell commands to pass to bash, not tool names.\n"
        "Preserve the required names and interfaces. Model source bugs faithfully unless the task requests a patch.\n"
        "Do not modify the provided input files or weaken a requested theorem.\n"
        "Write your submission to Candidate.lean in the workspace root.\n"
        "Use Lean/Lake diagnostics to check and repair it when the tools are available.\n"
        "Do not use sorry, admit, new axioms, or imported reference proofs.\n"
        "Your final response must include the full submission in one ```lean code block.\n"
        "Completion of this agent run does not itself mean that the task is solved.\n\n"
        "# Task\n" + json.dumps(task, ensure_ascii=False, indent=2) + "\n"
    )
    for skill in skills:
        prompt += f"\n# Approved skill: {skill['name']}\n{skill['content']}\n"
    return prompt
