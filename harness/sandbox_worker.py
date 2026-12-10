"""Root-owned guest RPC. Untrusted commands run in bwrap, never in this namespace."""
from __future__ import annotations

import base64
import ctypes
import json
import math
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

LIMIT = 16 * 1024 * 1024
MAX_FILES = 2048
UID = 65534


def path_in(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("invalid workspace path")
    if len(name.encode()) > 512:
        raise ValueError("workspace path is too long")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("path must be workspace-relative")
    p = root / relative
    if p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
        raise ValueError("path escapes workspace or is a symlink")
    return p


def mount_work(root: Path, size_mib: int):
    lib = ctypes.CDLL(None, use_errno=True)
    # bwrap's setup UID needs to traverse mount points before switching to UID.
    options = f"size={size_mib}m,mode=0777,uid={UID},gid={UID}".encode()
    if lib.mount(b"tmpfs", str(root).encode(), b"tmpfs", 6, options):
        raise OSError(ctypes.get_errno(), "Cannot create bounded workspace tmpfs")


def put_files(root: Path, files: dict):
    if len(files) > MAX_FILES:
        raise ValueError("too many input files")
    total = 0
    for name, value in files.items():
        p = path_in(root, name)
        data = base64.b64decode(value, validate=True)
        total += len(data)
        if total > LIMIT:
            raise ValueError("input upload exceeds 16 MiB")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(0o444)


def snapshot(root: Path) -> dict:
    result, total = {}, 0
    for source, excluded in ((root / "inputs", set()),
                             (root / "work", {p.name for p in (root / "inputs").iterdir()})):
        for folder, dirs, names in os.walk(source, followlinks=False):
            if Path(folder) == source:
                dirs[:] = [d for d in dirs if d not in excluded]
                names = [n for n in names if n not in excluded]
            dirs[:] = [d for d in dirs if d not in {".lake", ".git", "__pycache__"}
                       and not (Path(folder) / d).is_symlink()]
            for name in names:
                p = Path(folder) / name
                if p.is_symlink() or not p.is_file():
                    raise ValueError("cannot export a symlink or special file")
                if p.stat().st_size + total > LIMIT:
                    raise ValueError("workspace export exceeds 16 MiB")
                data = p.read_bytes()
                total += len(data)
                result[p.relative_to(source).as_posix()] = base64.b64encode(data).decode()
                if len(result) > MAX_FILES:
                    raise ValueError("too many workspace artifacts")
    return result


def visible(root: Path, name: str, *, writable=False) -> Path:
    path_in(root / "work", name)
    top = Path(name).parts[0] if Path(name).parts else ""
    if (root / "inputs" / top).exists():
        if writable:
            raise ValueError("provided task inputs are mounted read-only")
        return path_in(root / "inputs", name)
    return path_in(root / "work", name)


def isolated_argv(root: Path, policy: dict, value) -> list[str]:
    argv = ["/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--disable-userns",
            "--new-session", "--die-with-parent", "--cap-drop", "ALL", "--uid", str(UID),
            "--gid", str(UID), "--clearenv"]
    for folder in ("/usr", "/lib", "/lib64", "/bin"):
        if Path(folder).exists():
            argv += ["--ro-bind", folder, folder]
    argv += ["--dir", "/etc"]
    for file in ("/etc/ld.so.cache", "/etc/passwd", "/etc/group"):
        if Path(file).is_file():
            argv += ["--ro-bind", file, file]
    argv += ["--dir", "/opt", "--ro-bind", policy["lock"]["lean_directory"], "/opt/lean",
             "--proc", "/proc", "--dev", "/dev", "--size", str(policy["limits"]["tmp_mib"] * 1024 * 1024),
             "--tmpfs", "/tmp", "--bind", str(root / "work"), "/work"]
    for p in sorted((root / "inputs").iterdir()):
        target = root / "work" / p.name
        if not target.exists():
            target.mkdir() if p.is_dir() else target.touch()
        argv += ["--ro-bind", str(p), "/work/" + p.name]
    for key, val in {"PATH": "/opt/lean/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
                     "ELAN_TOOLCHAIN": policy["lock"]["lean_toolchain"]}.items():
        argv += ["--setenv", key, val]
    # The synthetic root and device/proc mounts must not be writable merely
    # because they are private. Only the explicitly bounded work/tmp mounts are.
    argv += ["--remount-ro", "/", "--remount-ro", "/dev", "--remount-ro", "/proc",
             "--chdir", "/work", "--"]
    return argv + (["/bin/bash", "-c", value] if isinstance(value, str) else value)


def command(root: Path, policy: dict, value, timeout: float) -> dict:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("invalid command timeout")
    if not isinstance(value, (str, list)) or not value:
        raise ValueError("invalid command")
    limits = policy["limits"]
    group = Path("/sys/fs/cgroup") / ("fwa-" + uuid.uuid4().hex)
    group.mkdir()
    try:
        (group / "pids.max").write_text(str(limits["pids"]))
        (group / "memory.max").write_text(str((limits["memory_mib"] - 128) * 1024 * 1024))
        (group / "memory.swap.max").write_text("0")
        if not (group / "cgroup.kill").exists():
            raise RuntimeError("cgroup.kill is required; refusing an unbounded command")

        def restrict():
            (group / "cgroup.procs").write_text(str(os.getpid()))
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits["file_mib"] * 1024 * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_CPU, (max(1, math.ceil(timeout)),) * 2)

        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            proc = subprocess.Popen(isolated_argv(root, policy, value), env={"PATH": "/usr/bin:/bin"},
                                    stdout=stdout, stderr=stderr, start_new_session=True, preexec_fn=restrict)
            timed_out = False
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                (group / "cgroup.kill").write_text("1")
                proc.wait()
            def read(stream):
                stream.seek(0)
                return stream.read(256 * 1024).decode("utf-8", errors="replace")
            return {"ok": not timed_out and proc.returncode == 0,
                    "exit_code": 124 if timed_out else proc.returncode,
                    "stdout": read(stdout), "stderr": read(stderr) + ("\nCommand timed out" if timed_out else ""),
                    "stdout_truncated": os.fstat(stdout.fileno()).st_size > 256 * 1024,
                    "stderr_truncated": os.fstat(stderr.fileno()).st_size > 256 * 1024}
    finally:
        if (group / "cgroup.kill").exists():
            (group / "cgroup.kill").write_text("1")
        for _ in range(20):
            try:
                group.rmdir()
                break
            except OSError:
                time.sleep(0.01)


def dispatch(request: dict) -> dict:
    if os.getuid() != 0:
        raise RuntimeError("Guest helper must run as root; untrusted commands drop privileges in bwrap")
    root = Path(request["root"])
    if not root.is_absolute() or ".." in root.parts or root.parent != Path("/var/lib/formalwebapi-runs"):
        raise ValueError("invalid sandbox workspace root")
    action, args = request["action"], request.get("args", {})
    if action == "init":
        root.mkdir(parents=True, exist_ok=False)
        (root / "inputs").mkdir()
        (root / "work").mkdir()
        put_files(root / "inputs", args["files"])
        policy = {"lock": request["lock"], "limits": request["limits"]}
        (root / "policy.json").write_text(json.dumps(policy))
        mount_work(root / "work", policy["limits"]["workspace_mib"])
        probe = command(root, policy, ["lean", "--version"], 10)
        if not probe["ok"] or "version 4.15.0," not in probe["stdout"]:
            raise RuntimeError("Locked Lean/bwrap/cgroup preflight failed: " + json.dumps(probe))
        return {"ok": True, "isolation": "bwrap+cgroup+bounded-tmpfs", "lean": probe["stdout"].strip()}
    if root.is_symlink() or not root.is_dir() or root.resolve() != root:
        raise ValueError("invalid sandbox workspace")
    policy = json.loads((root / "policy.json").read_text())
    if action == "cleanup":
        # Only the validated, host-owned per-workspace mount is removed.
        library = ctypes.CDLL(None, use_errno=True)
        if library.umount2(str(root / "work").encode(), 0):
            raise OSError(ctypes.get_errno(), "Cannot unmount owned workspace")
        shutil.rmtree(root)
        return {"ok": True}
    if action == "put":
        put_files(root / "inputs", args["files"])
        return {"ok": True}
    if action == "snapshot":
        return {"ok": True, "files": snapshot(root)}
    if action in {"command", "run_command"}:
        return command(root, policy, args["argv"] if action == "command" else args["command"], request["timeout"])
    if action == "list_dir":
        if args.get("path", ".") != ".":
            target = visible(root, args["path"])
            return {"ok": True, "entries": sorted(p.name for p in target.iterdir())[:200]}
        code = "import os,json; print(json.dumps(sorted(os.listdir('.'))))"
        result = command(root, policy, ["python3", "-I", "-c", code], request["timeout"])
        return {"ok": result["ok"], "entries": json.loads(result["stdout"]) if result["ok"] else [], "error": result["stderr"]}
    p = visible(root, args["path"], writable=action in {"write_file", "edit_file"})
    if action == "read_file":
        start, end = args.get("start_line", 1), args.get("end_line", args.get("start_line", 1) + 199)
        if type(start) is not int or type(end) is not int or start < 1 or end < start or end - start > 499:
            raise ValueError("invalid line range (maximum 500 lines)")
        if not p.is_file() or p.stat().st_size > LIMIT:
            raise ValueError("file exceeds read limit")
        lines = p.read_text().splitlines()
        return {"ok": True, "content": "\n".join(f"{i}: {lines[i-1]}" for i in range(start, min(end, len(lines)) + 1))}
    if action in {"write_file", "edit_file"}:
        if action == "write_file":
            content = args["content"]
        else:
            old, new = args["old_text"], args["new_text"]
            content = p.read_text()
            if not isinstance(old, str) or not old or content.count(old) != 1 or not isinstance(new, str):
                raise ValueError("old_text must occur exactly once; replacement must be text")
            content = content.replace(old, new, 1)
        if not isinstance(content, str) or len(content.encode()) > policy["limits"]["file_mib"] * 1024 * 1024:
            raise ValueError("invalid or oversized file content")
        p.parent.mkdir(parents=True, exist_ok=True)
        # bwrap maps namespace UID 65534 to guest UID 0 (a single-ID user map).
        # Retain guest ownership so the isolated shell can edit tool-created files.
        for parent in p.parents:
            if parent == root / "work":
                break
            os.chown(parent, 0, 0)
        p.write_text(content)
        os.chown(p, 0, 0)
        return {"ok": True, "path": args["path"]}
    raise ValueError("unknown sandbox action")


if __name__ == "__main__":
    try:
        result = dispatch(json.load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        result = {"ok": False, "error": f"{type(error).__name__}: {error}"}
    print(json.dumps(result))
