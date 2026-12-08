"""H3 native contract and security regressions; no model weights. FubukiHanasaki."""

import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import threading
import time

import httpx
import pytest
from pcc_agent.config import AgentConfig, ComfyVideoWorkflow
from pcc_agent.comfyui_video import (
    approved_video,
    video_path,
    validate_mp4,
    ComfyVideoBackend,
)
from pcc_agent.gui import toml_config
from pcc_agent.platform import discover
from pcc_agent.video_contract import VideoParameters
from pcc_agent.video_metrics import VideoMonitor
from conftest import register_node
from test_jobs import claim, lease


def graph_fixture():
    def n(kind, **inputs):
        return dict(class_type=kind, inputs=inputs)

    return {
        "unet": n(
            "UNETLoader",
            unet_name="minimax_h3_fl2va_pruned_nvfp4_calibrated.safetensors",
            weight_dtype="default",
        ),
        "clip": n(
            "CLIPLoader",
            clip_name="qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
            type="minimax",
            device="default",
        ),
        "lora": n(
            "LoraLoaderModelOnly",
            model=["unet", 0],
            lora_name="minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
            strength_model=1.0,
        ),
        "vae": n("VAELoader", vae_name="minimax_h3_video_vae_int8_convrot.safetensors"),
        "avae": n("VAELoader", vae_name="minimax_h3_audio_vae_fp32.safetensors"),
        "h3": n(
            "MiniMaxH3ImageToVideo",
            clip=["clip", 0],
            vae=["vae", 0],
            prompt="approved",
            width=960,
            height=544,
            length=243,
        ),
        "guider": n("BasicGuider", model=["lora", 0], conditioning=["h3", 0]),
        "noise": n("RandomNoise", noise_seed=20261201),
        "select": n("KSamplerSelect", sampler_name="res_multistep"),
        "schedule": n(
            "BasicScheduler",
            model=["lora", 0],
            scheduler="simple",
            steps=8,
            denoise=1.0,
        ),
        "sample": n(
            "SamplerCustomAdvanced",
            noise=["noise", 0],
            guider=["guider", 0],
            sampler=["select", 0],
            sigmas=["schedule", 0],
            latent_image=["h3", 1],
        ),
        "decode": n("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        "adecode": n("VAEDecodeAudio", samples=["sample", 0], vae=["avae", 0]),
        "video": n("CreateVideo", images=["decode", 0], audio=["adecode", 0], fps=24),
        "save": n(
            "SaveVideo",
            video=["video", 0],
            format="mp4",
            codec="h264",
            filename_prefix="test",
        ),
    }


def config(tmp_path, graph=None):
    file = tmp_path / "approved.json"
    file.write_text(json.dumps(graph or graph_fixture()))
    return AgentConfig(
        server="https://example.com",
        name="video",
        work_root=tmp_path,
        managed_commit_budget_mb=49152,
        managed_available_memory_mb={"comfyui:minimax-h3-nvfp4": 31283},
        comfyui_python=str(tmp_path / "python"),
        comfyui_script=str(tmp_path / "main.py"),
        comfyui_video_workflows={
            "minimax-h3-nvfp4": ComfyVideoWorkflow(
                file=file,
                workflow_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
                prompt_node="h3",
                seed_node="noise",
                output_node="save",
                models_directory=tmp_path / "models",
                ffprobe=tmp_path / "ffprobe",
                ffmpeg=tmp_path / "ffmpeg",
            )
        },
    )


def test_video_graph_only_mutates_prompt_seed_and_owned_output(tmp_path):
    cfg = config(tmp_path)
    before = cfg.comfyui_video_workflows["minimax-h3-nvfp4"].file.read_bytes()
    result = approved_video(cfg, "minimax-h3-nvfp4", {"prompt": "a rabbit", "seed": 9})
    expected = json.loads(before)
    expected["h3"]["inputs"]["prompt"] = "a rabbit"
    expected["noise"]["inputs"]["noise_seed"] = 9
    expected["save"]["inputs"] = result["save"]["inputs"]
    assert result == expected
    assert result["save"]["inputs"]["filename_prefix"].startswith("pcc-")
    assert cfg.comfyui_video_workflows["minimax-h3-nvfp4"].file.read_bytes() == before
    assert (
        approved_video(cfg, "minimax-h3-nvfp4", {"prompt": "x", "seed": None})["noise"][
            "inputs"
        ]["noise_seed"]
        == 20261201
    )


@pytest.mark.parametrize(
    "node,key,value",
    [
        ("h3", "width", 1024),
        ("h3", "length", 244),
        ("schedule", "steps", 4),
        ("clip", "device", "cpu"),
        ("unet", "weight_dtype", "fp8_e4m3fn"),
        ("select", "sampler_name", "euler"),
        ("video", "fps", 30),
        ("lora", "strength_model", 0.5),
        ("unet", "unet_name", "../foreign.safetensors"),
        ("h3", "first_frame", "local-secret.png"),
    ],
)
def test_video_graph_rejects_profile_drift(tmp_path, node, key, value):
    graph = graph_fixture()
    graph[node]["inputs"][key] = value
    cfg = config(tmp_path, graph)
    with pytest.raises(RuntimeError):
        approved_video(cfg, "minimax-h3-nvfp4", {"prompt": "test"})


def test_video_graph_hash_edges_and_nodes(tmp_path):
    cfg = config(tmp_path)
    cfg.comfyui_video_workflows["minimax-h3-nvfp4"].file.write_text("{}")
    with pytest.raises(RuntimeError, match="checksum"):
        approved_video(cfg, "minimax-h3-nvfp4", {"prompt": "x"})
    for change in ("unknown", "disconnected", "cycle"):
        graph = graph_fixture()
        if change == "unknown":
            graph["h3"]["class_type"] = "ExecuteShell"
        elif change == "disconnected":
            graph["spare"] = dict(class_type="BasicGuider", inputs={})
        else:
            graph["unet"]["inputs"]["bad"] = ["save", 0]
        cfg = config(tmp_path, graph)
        with pytest.raises(RuntimeError):
            approved_video(cfg, "minimax-h3-nvfp4", {"prompt": "x"})


def test_video_config_gui_roundtrip_and_fail_closed_capability(tmp_path):
    import tomllib

    cfg = config(tmp_path)
    values = cfg.model_dump(mode="json")
    assert (
        tomllib.loads(toml_config(values))["comfyui_video_workflows"]
        == values["comfyui_video_workflows"]
    )
    assert "comfyui:minimax-h3-nvfp4" not in discover(cfg, [], True)["workers"]
    assert (
        "comfyui:minimax-h3-nvfp4"
        in discover(cfg, [], True, {"minimax-h3-nvfp4"})["workers"]
    )
    with pytest.raises(ValueError):
        ComfyVideoWorkflow(
            **{
                **values["comfyui_video_workflows"]["minimax-h3-nvfp4"],
                "working_set_mb": 16384,
            }
        )


def register_video(env):
    _, c, auth, _ = env
    r = c.post(
        "/api/v1/admin/templates",
        headers=auth,
        json={
            "id": "h3",
            "name": "H3",
            "model": "minimax-h3-nvfp4",
            "kind": "ai.video",
            "worker": "comfyui:minimax-h3-nvfp4",
            "resources": {"cpu": 1, "memory_mb": 32768, "vram_mb": 1024},
            "max_timeout_seconds": 300,
        },
    )
    assert r.status_code == 201, r.text
    return c, auth


def test_video_api_selection_idempotency_limits_and_artifact_mime(env):
    c, auth = register_video(env)
    models = c.get("/v1/models?kind=video", headers=auth).json()["data"]
    assert [m["id"] for m in models] == ["minimax-h3-nvfp4"]
    assert models[0]["video_parameters"]["frames"] == 243
    body = dict(model="minimax-h3-nvfp4", prompt="a rabbit", seed=None)
    headers = {**auth, "Idempotency-Key": "h3-first"}
    r = c.post("/v1/videos/generations", headers=headers, json=body)
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    assert (
        c.post("/api/v1/videos/generations", headers=headers, json=body).json()[
            "job_id"
        ]
        == jid
    )
    assert (
        c.post(
            "/v1/videos/generations",
            headers=headers,
            json={**body, "prompt": "changed"},
        ).status_code
        == 409
    )
    for extra in (
        {"width": 1024},
        {"workflow": {}},
        {"seed": True},
        {"seed": -1},
        {"images": ["https://example.com/ref.png"]},
        {"steps": 4},
    ):
        assert (
            c.post(
                "/v1/videos/generations", headers=auth, json={**body, **extra}
            ).status_code
            == 422
        )
    assert (
        c.get("/api/v1/jobs?task_type=ai.video", headers=auth).json()["items"][0][
            "job_id"
        ]
        == jid
    )
    _, nh, _ = register_node(c, auth, workers=["comfyui:minimax-h3-nvfp4"])
    attempt = claim(c, nh).json()
    assert attempt["task_type"] == "ai.video" and attempt["input"] == {
        "prompt": "a rabbit"
    }
    assert attempt["limits"]["memory_mb"] == 32768
    data = b"\0\0\0\x18ftypmp42test"
    uploaded = c.post(
        f"/internal/v1/jobs/{jid}/artifacts",
        headers=nh,
        json={
            **lease(attempt),
            "name": "video.mp4",
            "media_type": "video/mp4",
            "data_base64": base64.b64encode(data).decode(),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    path = "/api/v1/artifacts/" + uploaded.json()["artifact_id"]
    assert c.get(path).status_code == 401
    r = c.get(path, headers=auth)
    assert r.content == data and r.headers["content-type"] == "video/mp4"


def test_video_update_defaults_and_no_backend_confusion(env):
    c, auth = register_video(env)
    r = c.put(
        "/api/v1/admin/templates/h3",
        headers=auth,
        json={
            "name": "H3 edited",
            "video_parameters": {"seed": 99},
            "resources": {"cpu": 1, "memory_mb": 36864, "vram_mb": 16384},
            "max_timeout_seconds": 300,
            "idle_seconds": 300,
        },
    )
    assert r.status_code == 200, r.text
    assert (
        c.get("/v1/models?kind=video", headers=auth).json()["data"][0][
            "video_parameters"
        ]["seed"]
        == 99
    )
    assert (
        c.post(
            "/api/v1/images/generations",
            headers=auth,
            json={"model": "minimax-h3-nvfp4", "prompt": "x"},
        ).status_code
        == 404
    )
    assert (
        c.post(
            "/api/v1/videos/generations",
            headers=auth,
            json={"model": "no-model", "prompt": "x"},
        ).status_code
        == 404
    )


def test_video_paths_reject_foreign_output_and_links(tmp_path):
    (tmp_path / "output").mkdir()
    good = tmp_path / "output" / "pcc-abc_00001_.mp4"
    good.write_bytes(b"video")
    entry = dict(filename=good.name, subfolder="", type="output")
    assert video_path(tmp_path, entry, "pcc-abc", 10) == good
    for fields in (
        {"filename": "../video.mp4"},
        {"subfolder": "../"},
        {"type": "temp"},
        {"filename": "pcc-foreign_00001_.mp4"},
    ):
        with pytest.raises(RuntimeError):
            video_path(tmp_path, {**entry, **fields}, "pcc-abc", 10)
    with pytest.raises(RuntimeError):
        video_path(tmp_path, entry, "pcc-abc", 2)
    good.unlink()
    good.symlink_to(tmp_path / "outside.mp4")
    with pytest.raises(RuntimeError):
        video_path(tmp_path, entry, "pcc-abc", 10)


def test_video_probe_checks_streams_and_full_decode(monkeypatch, tmp_path):
    import pcc_agent.comfyui_video as v

    cfg = config(tmp_path)
    profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    data = dict(
        streams=[
            dict(
                codec_type="video",
                codec_name="h264",
                width=960,
                height=544,
                r_frame_rate="24/1",
                nb_read_frames="243",
                duration="10.125",
            ),
            dict(
                codec_type="audio",
                codec_name="aac",
                sample_rate="32000",
                channels=2,
                duration="10.125",
            ),
        ]
    )
    calls = []

    def tool(command, *_):
        calls.append(command)
        return json.dumps(data).encode() if str(command[0]).endswith("ffprobe") else b""

    monkeypatch.setattr(v, "run_tool", tool)
    assert (
        validate_mp4(
            tmp_path / "test.mp4", profile, threading.Event(), time.monotonic() + 30
        )["frames"]
        == 243
    )
    assert len(calls) == 2 and "-xerror" in calls[1] and "file,pipe" in calls[0]
    data["streams"][0]["nb_read_frames"] = "242"
    with pytest.raises(RuntimeError):
        validate_mp4(
            tmp_path / "test.mp4", profile, threading.Event(), time.monotonic() + 30
        )


@pytest.mark.parametrize("bad", ["gpu", "ram", "sampling"])
def test_video_monitor_fails_closed(tmp_path, bad):
    profile = SimpleNamespace(peak_vram_mb=16384, peak_working_set_mb=16384)
    device = SimpleNamespace(used_bytes=lambda: (16385 if bad == "gpu" else 10) * 2**20)

    def sample():
        if bad == "sampling":
            raise RuntimeError("sampling failed")
        return (16385 if bad == "ram" else 10) * 2**20, 36000 * 2**20

    monitor = VideoMonitor(
        device,
        SimpleNamespace(memory_sample=sample),
        tmp_path / "evidence",
        profile,
        30000 * 2**20,
    )
    with pytest.raises(RuntimeError):
        monitor.start()


def test_video_monitor_records_units_timestamps_and_job_commit(tmp_path):
    profile = SimpleNamespace(peak_vram_mb=16384, peak_working_set_mb=16384)
    m = VideoMonitor(
        SimpleNamespace(used_bytes=lambda: 12000 * 2**20),
        SimpleNamespace(memory_sample=lambda: (13000 * 2**20, 36864 * 2**20)),
        tmp_path / "metrics",
        profile,
        31000 * 2**20,
    ).start()
    time.sleep(0.12)
    r = m.finish(success=True)
    assert r["accepted"] and r["sample_count"] >= 2 and r["interval_seconds"] == 0.1
    assert r["peaks"]["job_peak_commit_bytes"] == 36864 * 2**20
    assert r["peak_at"]["tree_working_set_bytes"] >= r["started_at"]
    assert "interval_seconds" in m.csv_path.read_text()


def test_video_native_history_completion_metrics_and_cleanup(tmp_path, monkeypatch):
    import pcc_agent.comfyui_video as module

    cfg = config(tmp_path)
    backend = ComfyVideoBackend(
        cfg, "minimax-h3-nvfp4", {"cpu": 1, "memory_mb": 36864, "vram_mb": 16384}
    )
    backend.video_profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    backend.video_parameters = VideoParameters().model_dump()
    backend.admission_available_bytes = 31000 * 2**20
    backend.nvml = SimpleNamespace(used_bytes=lambda: 12000 * 2**20, close=lambda: None)
    backend.controller.process = SimpleNamespace(
        memory_sample=lambda: (13000 * 2**20, 33500 * 2**20)
    )
    backend.controller.listener_ready = lambda _: True
    backend.controller.stop = lambda: None
    state = {}
    calls = []
    mp4 = b"\0\0\0\x18ftypmp42" + b"protocol-test"

    def transport(request):
        calls.append(request.url.path)
        if request.url.path == "/prompt":
            submitted = json.loads(request.content)["prompt"]
            state["graph"] = submitted
            name = submitted["save"]["inputs"]["filename_prefix"] + "_00001_.mp4"
            output = Path(backend.staging.name) / "output"
            output.mkdir(exist_ok=True)
            (output / name).write_bytes(mp4)
            state["entry"] = dict(filename=name, subfolder="", type="output")
            return httpx.Response(200, json={"prompt_id": "video-1"})
        if request.url.path == "/history/video-1":
            return httpx.Response(
                200,
                json={
                    "video-1": {
                        "status": {"completed": True},
                        "outputs": {"save": {"images": [state["entry"]]}},
                    }
                },
            )
        return httpx.Response(200, json={})

    backend.client.close()
    backend.client = httpx.Client(
        base_url="http://127.0.0.1:8189", transport=httpx.MockTransport(transport)
    )
    monkeypatch.setattr(
        module, "validate_mp4", lambda *_: {"width": 960, "height": 544, "frames": 243}
    )
    try:
        result = backend.generate({"prompt": "A rabbit", "seed": 18}, 1024 * 1024)
        assert (
            result["result"]["seed"] == 18 and result["result"]["resources"]["accepted"]
        )
        assert result["artifacts"][0]["media_type"] == "video/mp4"
        assert base64.b64decode(result["artifacts"][0]["data_base64"]) == mp4
        assert len(result["artifacts"]) == 3
        assert calls == ["/prompt", "/history/video-1", "/history"]
        assert not list((Path(backend.staging.name) / "output").iterdir())
        assert state["graph"]["schedule"]["inputs"]["steps"] == 8
    finally:
        backend.stop()


def test_video_cancelled_probe_process_is_reaped(tmp_path):
    import sys
    from pcc_agent.comfyui_video import run_tool

    stop = threading.Event()
    timer = threading.Timer(0.15, stop.set)
    timer.start()
    try:
        with pytest.raises(RuntimeError, match="cancelled"):
            run_tool(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                stop,
                time.monotonic() + 10,
            )
    finally:
        timer.join()


def test_video_launch_flags_are_separate_from_image_defaults(tmp_path):
    from pcc_agent.comfyui import ComfyUIBackend

    cfg = config(tmp_path)
    backend = ComfyVideoBackend(
        cfg, "minimax-h3-nvfp4", {"cpu": 1, "memory_mb": 36864, "vram_mb": 16384}
    )
    backend.video_profile = cfg.comfyui_video_workflows["minimax-h3-nvfp4"]
    assert "--disable-dynamic-vram" not in backend.startup_flags()
    assert "--cuda-malloc" in backend.startup_flags()
    assert backend.startup_environment()["PCC_TORCH_ALLOCATOR_MB"] == "12288"
    assert backend.startup_environment()["PCC_WORKING_SET_MB"] == "12288"
    assert ComfyUIBackend.startup_flags(backend) == ["--disable-dynamic-vram"]
    backend.stop()


def test_video_real_decoder_roundtrip_when_available(tmp_path):
    import shutil, subprocess

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip(
            "Real MP4 decode requires local ffmpeg and ffprobe; metadata/error paths covered with mocks"
        )
    profile = SimpleNamespace(ffmpeg=Path(ffmpeg), ffprobe=Path(ffprobe))
    path = tmp_path / "roundtrip.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=960x544:r=24",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=32000:cl=stereo",
            "-t",
            "10.125",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        timeout=30,
    )
    assert (
        validate_mp4(path, profile, threading.Event(), time.monotonic() + 30)["frames"]
        == 243
    )


def test_windows_working_set_limit_uses_explicit_hard_max(monkeypatch):
    import ctypes as C
    from unittest.mock import Mock
    from pcc_agent import managed_exec

    kernel = SimpleNamespace(
        GetCurrentProcess=Mock(return_value=123),
        SetProcessWorkingSetSizeEx=Mock(return_value=1),
    )
    monkeypatch.setattr(managed_exec, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(C, "WinDLL", lambda *_args, **_kwargs: kernel, raising=False)
    managed_exec.working_set_limit(12288)
    kernel.SetProcessWorkingSetSizeEx.assert_called_once_with(
        123, 2**20, 12288 * 2**20, 0x4
    )
    with pytest.raises(RuntimeError):
        managed_exec.working_set_limit(16384)


def test_job_memory_sampler_counts_only_live_owned_members(monkeypatch):
    from pcc_agent.windows_managed import WindowsManagedProcess
    import pcc_agent.windows_managed as module

    process = WindowsManagedProcess.__new__(WindowsManagedProcess)
    process.lock = threading.RLock()
    process.job = 99
    process.poll = lambda: None
    process.process_ids = lambda: [1, 2, 3]
    process._alive = lambda handle: handle != 3

    def member(handle, job, pointer):
        pointer._obj.value = handle != 2
        return 1

    def peak(job, kind, pointer, size, returned):
        assert kind == 9
        pointer._obj.peak_job_memory = 36864 * 2**20
        return 1

    process.kernel = SimpleNamespace(
        OpenProcess=lambda *args: args[-1],
        IsProcessInJob=member,
        CloseHandle=lambda _: 1,
        QueryInformationJobObject=peak,
    )
    monkeypatch.setattr(
        module.psutil,
        "Process",
        lambda pid: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=pid * 100)),
    )
    assert process.memory_sample() == (100, 36864 * 2**20)


def test_video_release_uses_fresh_job_and_refuses_unconfirmed_stop(tmp_path):
    from pcc_agent.services import ServiceManager, Service
    from pcc_agent.errors import WorkerStopUnconfirmed

    cfg = config(tmp_path)
    manager = ServiceManager(cfg)

    class Backend:
        def unload(self):
            pass

        def stop(self):
            pass

    service = Service(
        "h3",
        {"model": "minimax-h3-nvfp4"},
        idle_seconds=300,
        active_requests=1,
        backend=Backend(),
    )
    manager.release(service)
    assert service.backend is None and service.state == "stopped"

    class Bad(Backend):
        def stop(self):
            raise RuntimeError("cannot confirm stop")

    service.backend = Bad()
    service.active_requests = 1
    with pytest.raises(WorkerStopUnconfirmed):
        manager.release(service)
    assert service.backend is not None and service.state == "error"


def test_prepare_local_graph_fragment_and_wrapped_payload(tmp_path):
    from importlib.util import spec_from_file_location, module_from_spec
    import tomllib

    cfg = config(tmp_path, {"prompt": graph_fixture(), "client_id": "benchmark"})
    file = cfg.comfyui_video_workflows["minimax-h3-nvfp4"].file
    spec = spec_from_file_location(
        "prepare_h3", Path(__file__).resolve().parents[1] / "scripts" / "prepare_h3.py"
    )
    script = module_from_spec(spec)
    spec.loader.exec_module(script)
    fragment = script.prepare(
        file, tmp_path / "models", tmp_path / "ffprobe", tmp_path / "ffmpeg"
    )
    entry = tomllib.loads(fragment)["comfyui_video_workflows"]["minimax-h3-nvfp4"]
    assert entry["workflow_sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()
    assert entry["prompt_node"] == "h3"
    assert entry["allocator_mb"] == entry["working_set_mb"] == 12288


@pytest.mark.parametrize("reject", [None, "budget", "cpu", "vram"])
def test_video_execution_uses_commit_budget_not_physical_compute_allowance(
    tmp_path, monkeypatch, reject
):
    import pcc_agent.services as module
    from pcc_agent.execution import execute

    cfg = config(tmp_path).model_copy(
        update=dict(
            mode="shared",
            allocatable_cpu=1,
            allocatable_memory_mb=256,
            allocatable_vram_mb=16384,
            managed_commit_budget_mb=32768 if reject == "budget" else 49152,
        )
    )
    calls = []

    class Transport:
        def post(self, path, json):
            calls.append(path)
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: dict(
                    lease_expires_at=time.time() + 60,
                    server_time=time.time(),
                    cancel_requested=False,
                ),
            )

    class Worker:
        def __init__(self, *_):
            pass

        def poll(self):
            return 0

        def result(self):
            return {"result": {}, "artifacts": []}

        def stop(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(module, "InferenceWorker", Worker)
    agent = SimpleNamespace(
        config=cfg,
        services=object(),
        client=Transport(),
        heartbeat=lambda: None,
        latest_capabilities={"cpu_load": 0, "memory_load": 0},
    )
    execute(
        agent,
        dict(
            job_id="video",
            attempt_id="attempt",
            lease_token="token",
            task_type="ai.video",
            template={"id": "h3", "worker": "comfyui:minimax-h3-nvfp4"},
            input={"prompt": "rabbit"},
            limits={
                "cpu": 2 if reject == "cpu" else 1,
                "memory_mb": 36864,
                "vram_mb": 16385 if reject == "vram" else 16384,
            },
            deadline=time.time() + 60,
            server_time=time.time(),
        ),
    )
    assert any(p.endswith("/fail" if reject else "/complete") for p in calls)
    assert not (tmp_path / "active-attempt.json").exists()


def test_windows_system_commit_uses_page_counters_not_physical_memory(monkeypatch):
    from pcc_agent import windows_managed as module
    from unittest.mock import Mock

    def query(pointer, size):
        assert pointer._obj.cb == size
        pointer._obj.commit_limit = 10000
        pointer._obj.commit_total = 2500
        pointer._obj.page_size = 4096
        pointer._obj.physical_available = 1
        return 1

    library = SimpleNamespace(GetPerformanceInfo=Mock(side_effect=query))
    monkeypatch.setattr(
        module, "os", SimpleNamespace(name="nt", environ={"SystemRoot": "/windows"})
    )
    monkeypatch.setattr(
        module.C, "WinDLL", lambda *_args, **_kwargs: library, raising=False
    )
    assert module.available_commit_bytes() == 7500 * 4096
