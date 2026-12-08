"""Video reference boundaries, transport and conditioning. Author: FubukiHanasaki."""

import base64
import hashlib
import json

import pytest
from pcc_agent.comfyui_video import approved_video, stage_references
from pcc_agent.video_contract import video_input
from pcc_agent.config import ComfyVideoWorkflow
from test_video import config, graph_fixture, register_video
from conftest import register_node
from test_jobs import claim

PNG = (
    "data:image/png;base64,"
    + base64.b64encode(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
            "0000000b49444154789c636000020000050001a5f645400000000049454e44ae426082"
        )
    ).decode()
)


def enable_mode(c, auth, mode):
    r = c.put(
        "/api/v1/admin/templates/h3",
        headers=auth,
        json={
            "name": "H3",
            "video_parameters": {"image_mode": mode},
            "resources": {"cpu": 1, "memory_mb": 32768, "vram_mb": 1024},
            "max_timeout_seconds": 300,
            "idle_seconds": 300,
        },
    )
    assert r.status_code == 200, r.text


def test_api_validates_modes_and_preserves_order_to_agent(env):
    c, auth = register_video(env)
    body = {"model": "minimax-h3-nvfp4", "prompt": "rabbit", "images": [PNG]}
    assert c.post("/v1/videos/generations", headers=auth, json=body).status_code == 422
    enable_mode(c, auth, "first_last")
    assert (
        c.post(
            "/v1/videos/generations", headers=auth, json={**body, "images": [PNG] * 3}
        ).status_code
        == 422
    )
    body["images"] = [PNG, PNG]
    headers = {**auth, "Idempotency-Key": "two-images"}
    r = c.post("/v1/videos/generations", headers=headers, json=body)
    assert r.status_code == 202, r.text
    assert (
        c.post("/v1/videos/generations", headers=headers, json=body).json()["job_id"]
        == r.json()["job_id"]
    )
    _, nh, _ = register_node(c, auth, workers=["comfyui:minimax-h3-nvfp4"])
    task = claim(c, nh).json()
    assert task["input"] == {"prompt": "rabbit", "images": [PNG, PNG]}
    assert task["template"]["config"]["video_parameters"]["image_mode"] == "first_last"


@pytest.mark.parametrize(
    "images",
    [
        None,
        {},
        [True],
        ["file:///secret"],
        ["https://host/image"],
        ["data:image/png;base64,aaaa"],
        [PNG] * 10,
    ],
)
def test_reference_inputs_reject_invalid_content(images):
    with pytest.raises((ValueError, TypeError)):
        video_input({"prompt": "rabbit", "images": images})


def test_individual_size_and_request_budget(env):
    c, auth = register_video(env)
    enable_mode(c, auth, "references")
    # Nine near-limit inputs exceed the old 12 MiB body ceiling, but are each <=2 MiB.
    raw = base64.b64decode(PNG.split(",")[1])
    image = (
        "data:image/png;base64,"
        + base64.b64encode(raw + b"\0" * (2 * 1024 * 1024 - len(raw))).decode()
    )
    body = {"model": "minimax-h3-nvfp4", "prompt": "all nine", "images": [image] * 9}
    r = c.post("/v1/videos/generations", headers=auth, json=body)
    assert r.status_code == 202, r.text
    too_big = (
        "data:image/png;base64,"
        + base64.b64encode(raw + b"\0" * (2 * 1024 * 1024)).decode()
    )
    r = c.post(
        "/v1/videos/generations", headers=auth, json={**body, "images": [too_big]}
    )
    assert r.status_code == 422


def test_first_last_bindings_owned_paths_and_source_unchanged(tmp_path):
    cfg = config(tmp_path)
    profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    profile.image_mode = "first_last"
    before = profile.file.read_bytes()
    graph = approved_video(
        cfg,
        "minimax-h3-nvfp4",
        {"prompt": "rabbit", "images": [PNG, PNG]},
        {"image_mode": "first_last"},
    )
    assert graph["h3"]["inputs"]["first_frame"] == ["pcc_reference_0", 0]
    assert graph["h3"]["inputs"]["last_frame"] == ["pcc_reference_1", 0]
    assert profile.file.read_bytes() == before
    (tmp_path / "input").mkdir()
    stage_references(tmp_path, [PNG, PNG])
    assert (tmp_path / "input/reference-0.png").read_bytes() == base64.b64decode(
        PNG.split(",")[1]
    )
    with pytest.raises(FileExistsError):
        stage_references(tmp_path, [PNG])
    with pytest.raises(ValueError):
        approved_video(
            cfg,
            "minimax-h3-nvfp4",
            {"prompt": "x", "images": [PNG] * 3},
            {"image_mode": "first_last"},
        )
    with pytest.raises(RuntimeError, match="modes must match"):
        approved_video(
            cfg,
            "minimax-h3-nvfp4",
            {"prompt": "x", "images": [PNG]},
            {"image_mode": "references"},
        )


def test_staging_never_follows_links(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "input").symlink_to(outside, target_is_directory=True)
    with pytest.raises(RuntimeError):
        stage_references(tmp_path, [PNG])
    assert not list(outside.iterdir())


def test_reference_checkpoint_and_zero_based_autogrow_binding(tmp_path):
    graph = graph_fixture()
    del graph["lora"]
    graph["unet"]["inputs"]["unet_name"] = "minimax_h3_ref2va_nvfp4.safetensors"
    graph["h3"]["class_type"] = "MiniMaxH3ReferenceToVideo"
    graph["h3"]["inputs"]["ref_image_size"] = "match"
    graph["guider"]["inputs"]["model"] = ["unet", 0]
    graph["schedule"]["inputs"]["model"] = ["unet", 0]
    cfg = config(tmp_path, graph)
    profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    cfg.comfyui_video_workflows["minimax-h3-nvfp4"] = ComfyVideoWorkflow(
        **{
            **profile.model_dump(),
            "image_mode": "references",
            "reference_model_name": graph["unet"]["inputs"]["unet_name"],
            "reference_model_bytes": 123,
            "reference_model_sha256": "a" * 64,
        }
    )
    result = approved_video(
        cfg,
        "minimax-h3-nvfp4",
        {"prompt": "<Picture 1> rabbit", "images": [PNG] * 9},
        {"image_mode": "references"},
    )
    inputs = result["h3"]["inputs"]
    assert inputs["ref_images.ref_image_0"] == ["pcc_reference_0", 0]
    assert inputs["ref_images.ref_image_8"] == ["pcc_reference_8", 0]
    assert "ref_images.ref_image_9" not in inputs
    assert inputs["prompt"] == "<Picture 1> rabbit"
    with pytest.raises(ValueError):
        ComfyVideoWorkflow(**{**profile.model_dump(), "image_mode": "references"})
    # A hidden pre-bound image cannot bypass upload validation.
    graph["h3"]["inputs"]["ref_images.ref_image_0"] = "local-secret.png"
    profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    profile.file.write_text(json.dumps(graph))
    profile.workflow_sha256 = hashlib.sha256(profile.file.read_bytes()).hexdigest()
    with pytest.raises(RuntimeError):
        approved_video(
            cfg, "minimax-h3-nvfp4", {"prompt": "x"}, {"image_mode": "references"}
        )
