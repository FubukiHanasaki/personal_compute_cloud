import pytest
from pcc_agent.config import AgentConfig
from pcc_agent.platform import discover


def test_https_and_fail_closed_defaults(tmp_path):
    config = AgentConfig(
        server="https://example.com", name="any-name", work_root=tmp_path
    )
    assert config.mode == "maintenance"
    assert not config.enable_compute
    with pytest.raises(ValueError):
        AgentConfig(
            server="http://remote.example", name="node", allow_development_http=True
        )
    with pytest.raises(ValueError):
        AgentConfig(server="https://user:password@example.com", name="node")
    with pytest.raises(ValueError):
        AgentConfig(server="https://example.com", name="node", version=2)
    assert AgentConfig(
        server="http://127.0.0.1:8000", name="node", allow_development_http=True
    )


def test_platform_discovery_never_silently_downgrades_isolation(monkeypatch, tmp_path):
    import pcc_agent.platform as platform_adapter

    monkeypatch.setattr(platform_adapter, "gpu_metrics", lambda: [])
    config = AgentConfig(
        server="https://example.com",
        name="arbitrary-hardware",
        work_root=tmp_path,
        enable_compute=True,
        enable_synthetic_ai=True,
    )
    report = discover(config, isolation=[])
    assert report["workers"] == []
    for resource in ("cpu", "memory_mb", "vram_mb"):
        assert report["allocatable"][resource] <= report["physical"][resource]


def test_gpu_recovery_filters_individual_devices(monkeypatch):
    from pcc_agent import platform
    import subprocess

    def query(command, **kwargs):
        assert command[1].endswith("pstate,gpu_recovery_action")
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=(
                "Bad, GPU-a, 6144, 13, 5795, P8, Reset\n"
                "Bad, GPU-b, 6144, 13, 5795, P0, Reboot\n"
                "Bad, GPU-c, 6144, 13, 5795, P0, Drain and Reset\n"
                "Bad, GPU-d, 6144, 13, [Unknown Error], P0, None\n"
                "Good, GPU-e, 6144, 13, 5795, P8, [N/A]\n"
                "Good, GPU-f, 6144, 13, 5795, P0, None\n"
            ),
        )

    monkeypatch.setattr(platform.shutil, "which", lambda _: "nvidia-smi")
    monkeypatch.setattr(platform.subprocess, "run", query)
    assert [gpu["uuid"] for gpu in platform.gpu_metrics()] == ["GPU-e", "GPU-f"]


@pytest.mark.parametrize("code", [2, 9])
def test_gpu_legacy_driver_only_retries_invalid_field(monkeypatch, code):
    from pcc_agent import platform
    import subprocess

    def query(command, **kwargs):
        if "gpu_recovery_action" in command[1]:
            raise subprocess.CalledProcessError(code, command)
        assert code == 2 and command[1].endswith("pstate")
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=(
                "Bad, GPU-a, 6144, 13, 5795, [GPU requires reset]\n"
                "Good, GPU-b, 6144, 13, 5795, P8\n"
            ),
        )

    monkeypatch.setattr(platform.shutil, "which", lambda _: "nvidia-smi")
    monkeypatch.setattr(platform.subprocess, "run", query)
    assert [gpu["uuid"] for gpu in platform.gpu_metrics()] == (
        ["GPU-b"] if code == 2 else []
    )
