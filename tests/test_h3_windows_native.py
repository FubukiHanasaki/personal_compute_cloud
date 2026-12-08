"""Opt-in workstation acceptance; never substitute mocks for native evidence. FubukiHanasaki."""

import base64
import ctypes
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from pcc_agent.config import AgentConfig
from pcc_agent.comfyui_video import ComfyVideoBackend
from pcc_agent.video_contract import VideoParameters
from pcc_agent.inference import image_bytes
from pcc_agent.platform import discover
from pcc_agent.memory import resource_block_reason

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("PCC_H3_NATIVE") != "1",
    reason="Requires explicit PCC_H3_NATIVE=1 on the configured Windows H3 workstation",
)


def backend():
    assert not ctypes.windll.shell32.IsUserAnAdmin(), "Use a standard account"
    path = os.environ.get("PCC_H3_AGENT_CONFIG")
    if not path:
        pytest.skip("PCC_H3_AGENT_CONFIG must point to the local approved Agent config")
    cfg = AgentConfig.load(path)
    model = os.environ.get("PCC_H3_MODEL", "minimax-h3-nvfp4")
    cfg.work_root.mkdir(parents=True, exist_ok=True)
    resources = {"cpu": cfg.allocatable_cpu, "memory_mb": 36864, "vram_mb": 16384}
    assert cfg.managed_commit_budget_mb >= resources["memory_mb"]
    caps = discover(cfg, [], True, {model})
    assert (
        resource_block_reason(
            caps,
            "comfyui:" + model,
            resources,
            {"cpu": 0, "memory_mb": 0, "vram_mb": 0},
        )
        is None
    )
    instance = ComfyVideoBackend(cfg, model, resources)
    instance.video_parameters = VideoParameters(
        image_mode=cfg.comfyui_video_workflows[model].image_mode
    ).model_dump()
    return instance


def reference_images():
    paths = json.loads(os.environ.get("PCC_H3_REFERENCE_IMAGES", "[]"))
    assert isinstance(paths, list) and len(paths) <= 9
    images = []
    for name in paths:
        path = Path(name)
        mime = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}[
            path.suffix.lower()
        ]
        with path.open("rb") as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        uri = f"data:image/{mime};base64," + base64.b64encode(raw).decode()
        image_bytes(uri)
        images.append(uri)
    return images


def test_h3_native_owned_job_audio_video_and_dual_memory_acceptance():
    instance = backend()
    try:
        instance.start()
        result = instance.generate(
            {
                "prompt": "A white rabbit on a quiet meadow. Gentle wind and birdsong.",
                "seed": 20261201,
                "images": reference_images(),
            },
            10 * 2**20,
            300,
        )
        assert result["result"]["resources"]["reference_image_count"] == len(
            reference_images()
        )
        assert result["result"]["frames"] == 243
        assert result["result"]["resources"]["accepted"]
        assert result["result"]["resources"]["peaks"]["gpu_used_bytes"] <= 16 * 2**30
        assert (
            result["result"]["resources"]["peaks"]["tree_working_set_bytes"]
            <= 16 * 2**30
        )
        assert result["artifacts"][0]["media_type"] == "video/mp4"
        output = instance.config.work_root / "h3-native-acceptance.mp4"
        output.write_bytes(base64.b64decode(result["artifacts"][0]["data_base64"]))
    finally:
        instance.stop()
    assert instance.controller.process.process_ids() == []
    assert not Path(instance.staging.name).exists()


def test_h3_native_cancel_stops_owned_job_and_cleans_staging():
    instance = backend()
    try:
        instance.start()
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(
                instance.generate,
                {
                    "prompt": "A calm forest with birdsong.",
                    "seed": 20261201,
                    "images": reference_images(),
                },
                10 * 2**20,
                300,
            )
            time.sleep(2)
            instance.stop()
            with pytest.raises(Exception):
                task.result(timeout=20)
        assert instance.controller.process.process_ids() == []
        assert not Path(instance.staging.name).exists()
    finally:
        instance.stop()
