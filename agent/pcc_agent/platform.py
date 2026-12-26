import json
import logging
import os
import platform
import shutil
import subprocess
import csv
import io
import re
import psutil


_gpu_faults = set()


def _gpu_query(executable, recovery):
    fields = "name,uuid,memory.total,memory.used,memory.free,pstate"
    if recovery:
        fields += ",gpu_recovery_action"
    return subprocess.run(
        [executable, "--query-gpu=" + fields, "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    ).stdout


def gpu_metrics():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return []
    try:
        try:
            output = _gpu_query(executable, recovery=True)
            columns = 7
        except subprocess.CalledProcessError as exc:
            # Older nvidia-smi rejects the recovery field as an invalid argument.
            if exc.returncode != 2:
                raise
            output = _gpu_query(executable, recovery=False)
            columns = 6
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    devices = []
    for line in output.splitlines():
        parts = [part.strip() for part in line.rsplit(",", columns - 1)]
        if len(parts) != columns:
            continue
        name, uuid, total, used, free, pstate = parts[:6]
        action = parts[6] if columns == 7 else "N/A"
        # Even after a fatal GSP fault NVML can return plausible free VRAM.
        if action not in {"None", "[N/A]", "N/A"} or not re.fullmatch(
            r"P[0-9]+|\[N/A\]|N/A", pstate
        ):
            if uuid not in _gpu_faults:
                logging.getLogger(__name__).warning(
                    "Excluding %s from scheduling (pstate=%s, recovery=%s)",
                    name,
                    pstate,
                    action,
                )
                _gpu_faults.add(uuid)
            continue
        try:
            metrics = dict(total_mb=int(total), used_mb=int(used), free_mb=int(free))
        except ValueError:
            continue
        _gpu_faults.discard(uuid)
        devices.append({"name": name, "uuid": uuid, **metrics})
    return devices


def isolation_capabilities(config=None):
    if platform.system() == "Windows" and config is not None:
        from .windows_sandbox import probe

        return ["windows-appcontainer-job"] if probe(config) else []
    # Linux bubblewrap must actually work with this host's namespace policy.
    executable = shutil.which("bwrap") if platform.system() == "Linux" else None
    if executable:
        try:
            subprocess.run(
                [
                    executable,
                    "--unshare-all",
                    "--die-with-parent",
                    "--ro-bind",
                    "/",
                    "/",
                    "--",
                    "/bin/true",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=True,
            )
            return ["linux-bwrap-rlimit"]
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def managed_isolation_available():
    if platform.system() == "Windows":
        from .windows_managed import probe

        return probe()
    if platform.system() != "Linux" or not shutil.which("systemd-run"):
        return False
    try:
        subprocess.run(
            [
                "systemd-run",
                "--user",
                "--scope",
                "--quiet",
                "-p",
                "MemoryMax=128M",
                "-p",
                "CPUQuota=100%",
                "-p",
                "TasksMax=16",
                "/usr/bin/true",
            ],
            capture_output=True,
            timeout=5,
            check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def discover(config, isolation=None, managed=None, video_ready=None):
    vm = psutil.virtual_memory()
    gpus = gpu_metrics()
    total_vram = max((g["total_mb"] for g in gpus), default=0)
    available_vram = max(
        (g.get("free_mb", g["total_mb"] - g["used_mb"]) for g in gpus), default=0
    )
    physical = {
        "cpu": psutil.cpu_count() or 1,
        "memory_mb": vm.total // 2**20,
        "vram_mb": total_vram,
    }
    allocatable = {
        "cpu": min(physical["cpu"], config.allocatable_cpu),
        "memory_mb": min(physical["memory_mb"], config.allocatable_memory_mb),
        "vram_mb": min(total_vram, config.allocatable_vram_mb),
    }
    isolation = isolation if isolation is not None else isolation_capabilities(config)
    compute_isolated = bool(
        {"linux-bwrap-rlimit", "windows-appcontainer-job"}.intersection(isolation)
    )
    needs_managed = bool(
        (config.ollama_executable and config.ollama_models)
        or config.embedding_python
        or (config.ninfer_executable and config.ninfer_models)
        or (
            config.comfyui_python
            and config.comfyui_script
            and (config.comfyui_workflows or config.comfyui_video_workflows)
        )
    )
    managed = (
        managed_isolation_available()
        if managed is None and needs_managed
        else bool(managed)
    )
    workers = []
    if config.embedding_python and managed:
        from .embedding import supported
        from .embedding_contract import WORKER

        if supported(config) and any(
            g.get("uuid") == config.embedding_gpu_device for g in gpus
        ):
            workers.append(WORKER)
    if config.enable_compute and compute_isolated:
        workers.append("compute.stats")
    if config.enable_synthetic_ai and compute_isolated:
        workers.extend(["synthetic.chat", "synthetic.image"])
    if config.ollama_executable and config.ollama_models and managed:
        workers.extend("ollama:" + m for m in config.ollama_models)
    if (
        config.comfyui_python
        and config.comfyui_script
        and config.comfyui_workflows
        and managed
    ):
        workers.extend("comfyui:" + name for name in config.comfyui_workflows)
    if config.comfyui_python and config.comfyui_script and managed:
        workers.extend(
            "comfyui:" + name
            for name in config.comfyui_video_workflows
            if name in (video_ready or set())
        )
    if config.ninfer_executable and config.ninfer_models and managed:
        workers.extend("ninfer:" + name for name in config.ninfer_models)
    return {
        "physical": physical,
        "managed_commit_budget_mb": config.managed_commit_budget_mb,
        "managed_available_memory_mb": config.managed_available_memory_mb,
        "allocatable": allocatable,
        "available": {
            "cpu": physical["cpu"],
            "memory_mb": vm.available // 2**20,
            "vram_mb": available_vram,
        },
        "workers": workers,
        "gpu": [
            {
                **{k: v for k, v in g.items() if k != "uuid"},
                **(
                    {"embedding": True}
                    if config.embedding_gpu_device
                    and g.get("uuid") == config.embedding_gpu_device
                    else {}
                ),
            }
            for g in gpus
        ],
        "cpu_load": psutil.cpu_percent(),
        "memory_load": vm.percent,
        "disk_free_mb": shutil.disk_usage(config.work_root).free // 2**20,
        "isolation": [
            *isolation,
            *(
                [
                    "windows-managed-job"
                    if platform.system() == "Windows"
                    else "linux-user-cgroup"
                ]
                if managed
                else []
            ),
        ],
    }


def secure_windows_path(path):
    if os.name != "nt":
        return
    from pathlib import Path

    system = Path(os.environ["SystemRoot"]) / "System32"
    identity = subprocess.run(
        [str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    # Account names may use a different Windows code page; only the ASCII SID
    # is needed, so undecodable display-name bytes must not break enrollment.
    sid = next(
        csv.reader(io.StringIO(identity.stdout.decode("utf-8", errors="replace")))
    )[-1]
    if not re.fullmatch(r"S-1-[0-9-]+", sid):
        raise RuntimeError("Unable to determine runtime account SID")
    permission = "(OI)(CI)F" if path.is_dir() else "F"
    subprocess.run(
        [
            str(system / "icacls.exe"),
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"*{sid}:{permission}",
            "/Q",
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )


def save_credential(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # O_EXCL prevents overwriting an enrolled identity or following a symlink.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as file:
        # Apply the DACL before writing any credential bytes on Windows.
        secure_windows_path(path)
        json.dump(data, file)
