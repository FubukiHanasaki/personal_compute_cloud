"""Approved H3 text-to-video, owned processes and verified MP4s. FubukiHanasaki."""

import base64
import copy
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid
import psutil
from .comfyui import ComfyUIBackend
from .inference import image_seed, image_bytes
from .video_contract import VideoParameters, video_input
from .video_metrics import NvmlDevice, VideoMonitor

MODELS = {
    "UNETLoader": (
        "unet_name",
        "diffusion_models",
        "minimax_h3_fl2va_pruned_nvfp4_calibrated.safetensors",
    ),
    "CLIPLoader": (
        "clip_name",
        "text_encoders",
        "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    ),
    "LoraLoaderModelOnly": (
        "lora_name",
        "loras",
        "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    ),
}
VAES = {
    "minimax_h3_video_vae_int8_convrot.safetensors",
    "minimax_h3_audio_vae_fp32.safetensors",
}
MAIN_BYTES = 12693694048
MAIN_SHA256 = "c9ef6ac8548e9c16dfa2eb7d5464f747a720ff79a5917c8ffa4e7a91c6522f4c"
ALLOWED = set(MODELS) | {
    "VAELoader",
    "MiniMaxH3ImageToVideo",
    "MiniMaxH3ReferenceToVideo",
    "BasicGuider",
    "KSamplerSelect",
    "BasicScheduler",
    "RandomNoise",
    "SamplerCustomAdvanced",
    "VAEDecode",
    "VAEDecodeAudio",
    "CreateVideo",
    "SaveVideo",
    "PrimitiveInt",
    "PrimitiveFloat",
    "PrimitiveStringMultiline",
}


def approved_video(config, model, data, parameters=None):
    profile = config.comfyui_video_workflows[model]
    settings = VideoParameters(**(parameters or {}))
    video_input(data, settings.model_dump())
    if data.get("images") and settings.image_mode != profile.image_mode:
        raise RuntimeError("Server and local video reference modes must match")
    reference = profile.image_mode == "references"
    conditioning_kind = (
        "MiniMaxH3ReferenceToVideo" if reference else "MiniMaxH3ImageToVideo"
    )
    with profile.file.open("rb") as file:
        raw = file.read(1024 * 1024 + 1)
    if (
        len(raw) > 1024 * 1024
        or hashlib.sha256(raw).hexdigest() != profile.workflow_sha256
    ):
        raise RuntimeError("Approved video workflow checksum changed")
    graph = json.loads(raw)
    if (
        isinstance(graph, dict)
        and isinstance(graph.get("prompt"), dict)
        and set(graph) <= {"prompt", "client_id"}
    ):
        graph = graph["prompt"]
    if not isinstance(graph, dict) or not 1 <= len(graph) <= 64:
        raise RuntimeError("Invalid approved video graph")
    for key, node in graph.items():
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,80}", key)
            or not isinstance(node, dict)
            or node.get("class_type") not in ALLOWED
            or not isinstance(node.get("inputs"), dict)
        ):
            raise RuntimeError("Unapproved video node")

    def scalar(value):
        if not isinstance(value, list):
            return value
        if len(value) != 2 or value[1] != 0 or value[0] not in graph:
            raise RuntimeError("Invalid fixed video binding")
        node = graph[value[0]]
        if node["class_type"] not in {
            "PrimitiveInt",
            "PrimitiveFloat",
            "PrimitiveStringMultiline",
        }:
            raise RuntimeError(
                "Video profile must use fixed literal or primitive inputs"
            )
        return node["inputs"]["value"]

    def nodes(kind):
        return [n["inputs"] for n in graph.values() if n["class_type"] == kind]

    # Every checked node must be in the output dependency tree, with no cycles.
    visited, visiting = set(), set()

    def visit(key):
        if key in visiting or key not in graph:
            raise RuntimeError("Invalid video dependency graph")
        if key in visited:
            return
        visiting.add(key)
        for value in graph[key]["inputs"].values():
            if isinstance(value, list):
                if len(value) != 2 or type(value[1]) is not int or value[1] < 0:
                    raise RuntimeError("Invalid video edge")
                visit(value[0])
        visiting.remove(key)
        visited.add(key)

    if graph.get(profile.output_node, {}).get("class_type") != "SaveVideo":
        raise RuntimeError("Output must bind SaveVideo")
    visit(profile.output_node)
    if visited != set(graph):
        raise RuntimeError("Video graph contains disconnected nodes")
    for kind in (
        "UNETLoader",
        "CLIPLoader",
        conditioning_kind,
        "BasicGuider",
        "KSamplerSelect",
        "BasicScheduler",
        "RandomNoise",
        "CreateVideo",
        "SaveVideo",
        "SamplerCustomAdvanced",
        "VAEDecode",
        "VAEDecodeAudio",
    ):
        if len(nodes(kind)) != 1:
            raise RuntimeError("Video graph must contain exactly one " + kind)
    if len(nodes("LoraLoaderModelOnly")) != (0 if reference else 1):
        raise RuntimeError("Reference workflow cannot reuse the FL2VA Turbo LoRA")
    if nodes("MiniMaxH3ImageToVideo" if reference else "MiniMaxH3ReferenceToVideo"):
        raise RuntimeError("Mixed H3 conditioning modes are forbidden")
    h3 = nodes(conditioning_kind)[0]
    if (
        tuple(scalar(h3.get(k)) for k in ("width", "height", "length"))
        != (
            960,
            544,
            243,
        )
        or any(
            k in h3
            for k in (
                "first_frame",
                "last_frame",
                "ref_images",
                "ref_videos",
                "ref_audios",
                "ref_video_audios",
            )
        )
        or any(k.startswith("ref_") for k in h3 if k != "ref_image_size")
    ):
        # References are injected only after validating the approved source graph.
        raise RuntimeError(
            "Only the approved 960x544/243-frame text-to-video profile is supported"
        )
    if reference and h3.get("ref_image_size", "match") != "match":
        raise RuntimeError("Reference images must use the bounded match sizing policy")
    if any(
        scalar(nodes(kind)[0].get(key)) != value
        for kind, key, value in (
            ("UNETLoader", "weight_dtype", "default"),
            ("CLIPLoader", "type", "minimax"),
            ("CLIPLoader", "device", "default"),
            *(
                ([("LoraLoaderModelOnly", "strength_model", 1.0)])
                if not reference
                else []
            ),
            ("KSamplerSelect", "sampler_name", "res_multistep"),
            ("BasicScheduler", "scheduler", "simple"),
            ("BasicScheduler", "steps", 8),
            ("BasicScheduler", "denoise", 1.0),
            ("CreateVideo", "fps", 24),
        )
    ):
        raise RuntimeError("Video sampling settings differ from the approved profile")
    if (
        len(nodes("VAELoader")) != 2
        or {n.get("vae_name") for n in nodes("VAELoader")} != VAES
    ):
        raise RuntimeError("Approved native video and audio VAEs are required")
    for kind, (key, _, name) in MODELS.items():
        if reference and kind == "LoraLoaderModelOnly":
            continue
        if reference and kind == "UNETLoader":
            name = profile.reference_model_name
        if nodes(kind)[0].get(key) != name:
            raise RuntimeError("Video model file differs from the approved profile")
    if graph.get(profile.seed_node, {}).get("class_type") != "RandomNoise":
        raise RuntimeError("Video seed must bind RandomNoise")
    target = graph.get(profile.prompt_node, {})
    prompt_key = "prompt" if target.get("class_type") == conditioning_kind else "value"
    if target.get("class_type") not in {
        conditioning_kind,
        "PrimitiveStringMultiline",
    }:
        raise RuntimeError("Video prompt binding is invalid")
    if prompt_key == "value" and h3.get("prompt") != [profile.prompt_node, 0]:
        raise RuntimeError("Prompt primitive must feed the H3 prompt")
    graph = copy.deepcopy(graph)
    graph[profile.prompt_node]["inputs"][prompt_key] = data["prompt"]
    graph[profile.seed_node]["inputs"]["noise_seed"] = image_seed(
        data.get("seed"), settings.seed
    )
    graph[profile.output_node]["inputs"].update(
        filename_prefix="pcc-" + uuid.uuid4().hex, format="mp4", codec="h264"
    )
    conditioning_id = next(
        k for k, n in graph.items() if n["class_type"] == conditioning_kind
    )
    for index, _ in enumerate(data.get("images", [])):
        node_id = "pcc_reference_" + str(index)
        if node_id in graph:
            raise RuntimeError(
                "Reserved reference node ID collides with approved graph"
            )
        graph[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": f"reference-{index}.png"},
        }
        inputs = graph[conditioning_id]["inputs"]
        if reference:
            # Comfy's Autogrow slots are zero-based; prompt <Picture N> labels are 1-based.
            inputs[f"ref_images.ref_image_{index}"] = [node_id, 0]
        else:
            inputs["first_frame" if index == 0 else "last_frame"] = [node_id, 0]
    return graph


def stage_references(staging, images):
    if not images:
        return
    root = Path(staging)
    directory = root / "input"
    for path in (root, directory):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise RuntimeError("Video reference directory must not be a link")
    if not directory.is_dir():
        raise RuntimeError("Owned reference input directory is missing")
    for index, url in enumerate(images):
        # Fixed internal names, never a user-supplied filename or URL fetch.
        path = directory / f"reference-{index}.png"
        with path.open("xb") as stream:
            stream.write(image_bytes(url))


@lru_cache(maxsize=8)
def model_digest(path, size, modified):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def local_preflight(config, model):
    profile = config.comfyui_video_workflows[model]
    if os.name != "nt" or not config.comfyui_gpu_device:
        raise RuntimeError(
            "This accepted video profile requires Windows and an NVIDIA GPU UUID"
        )
    approved_video(config, model, {"prompt": "validation"})
    for file in (profile.ffprobe, profile.ffmpeg):
        if not file.is_absolute() or not file.is_file():
            raise RuntimeError(
                "Approved absolute ffprobe/ffmpeg executable is required"
            )
        import threading

        version = run_tool([file, "-version"], threading.Event(), time.monotonic() + 5)
        expected = b"ffprobe version" if file == profile.ffprobe else b"ffmpeg version"
        if not version.startswith(expected):
            raise RuntimeError(
                "Configured media tool does not identify as ffprobe/ffmpeg"
            )
    root = profile.models_directory
    if not root.is_absolute() or not root.is_dir():
        raise RuntimeError("Approved absolute video model directory is required")
    for kind, (_, folder, name) in MODELS.items():
        if profile.image_mode == "references":
            if kind == "LoraLoaderModelOnly":
                continue
            if kind == "UNETLoader":
                name = profile.reference_model_name
        if not (root / folder / name).is_file():
            raise RuntimeError("Missing approved video model: " + name)
    for name in VAES:
        if not (root / "vae" / name).is_file():
            raise RuntimeError("Missing approved video VAE")
    reference = profile.image_mode == "references"
    main = (
        root
        / "diffusion_models"
        / (profile.reference_model_name if reference else MODELS["UNETLoader"][2])
    )
    stat = main.stat()
    if stat.st_size != (
        profile.reference_model_bytes if reference else MAIN_BYTES
    ) or model_digest(str(main), stat.st_size, stat.st_mtime_ns) != (
        profile.reference_model_sha256 if reference else MAIN_SHA256
    ):
        raise RuntimeError(
            "H3 NVFP4 model size/checksum does not match the accepted workstation model"
        )


def run_tool(command, cancelled, deadline):
    process = subprocess.Popen(
        list(map(str, command)), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    try:
        while True:
            if cancelled.is_set() or time.monotonic() >= deadline:
                raise RuntimeError("Video validation was cancelled or timed out")
            try:
                stdout, _ = process.communicate(timeout=0.1)
                if process.returncode != 0 or len(stdout) > 256 * 1024:
                    raise RuntimeError("Video decoder/probe failed")
                return stdout
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def validate_mp4(path, profile, cancelled, deadline):
    raw = run_tool(
        [
            profile.ffprobe,
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-count_frames",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,nb_read_frames,sample_rate,channels,duration:format=duration",
            "-of",
            "json",
            path,
        ],
        cancelled,
        min(deadline, time.monotonic() + 30),
    )
    info = json.loads(raw)
    streams = info.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if len(streams) != 2 or len(video) != 1 or len(audio) != 1:
        raise RuntimeError("Video must contain one video and one audio stream")
    v, a = video[0], audio[0]
    if (
        v.get("codec_name") != "h264"
        or (v.get("width"), v.get("height")) != (960, 544)
        or Fraction(v.get("r_frame_rate", "0")) != 24
        or int(v.get("nb_read_frames", 0)) != 243
        or a.get("codec_name") != "aac"
        or int(a.get("sample_rate", 0)) != 32000
        or a.get("channels") != 2
        or abs(
            float(a.get("duration", info.get("format", {}).get("duration", 0))) - 10.125
        )
        > 0.1
        or abs(
            float(v.get("duration", info.get("format", {}).get("duration", 0))) - 10.125
        )
        > 0.05
    ):
        raise RuntimeError("MP4 streams differ from the accepted H3 video profile")
    run_tool(
        [
            profile.ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        cancelled,
        min(deadline, time.monotonic() + 30),
    )
    return dict(
        width=960,
        height=544,
        frames=243,
        fps=24,
        duration_seconds=10.125,
        video_codec="h264",
        audio_codec="aac",
        audio_sample_rate=32000,
        audio_channels=2,
    )


def video_path(staging, entry, prefix, max_bytes):
    name, folder = entry.get("filename", ""), entry.get("subfolder", "")
    if (
        entry.get("type") != "output"
        or not re.fullmatch(re.escape(prefix) + r"_[0-9]+_?\.mp4", name)
        or folder
    ):
        raise RuntimeError("Video output path is not owned by this task")
    staging_path = Path(staging)
    if (
        staging_path.is_symlink()
        or getattr(staging_path, "is_junction", lambda: False)()
    ):
        raise RuntimeError("Video staging root must not be a link")
    root = staging_path.resolve(strict=True)
    path = root / "output" / name
    for part in (root / "output", path):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise RuntimeError("Video output links are forbidden")
    if not path.is_file() or not path.resolve(strict=True).is_relative_to(
        root / "output"
    ):
        raise RuntimeError("Video output is outside the owned task directory")
    if not 0 < path.stat().st_size <= max_bytes:
        raise RuntimeError("Video output exceeds the artifact limit")
    return path


class ComfyVideoBackend(ComfyUIBackend):
    def start(self):
        self.video_profile = self.config.comfyui_video_workflows[self.model]
        local_preflight(self.config, self.model)
        from .windows_managed import available_commit_bytes

        self.admission_available_commit_bytes = available_commit_bytes()
        if self.admission_available_commit_bytes <= 0:
            raise RuntimeError("System commit space is exhausted")
        self.admission_available_bytes = psutil.virtual_memory().available
        self.process_started_at = time.time()
        self.process_started = time.monotonic()
        self.nvml = NvmlDevice(self.config.comfyui_gpu_device)
        self.nvml.used_bytes()  # Fail closed before spawning.
        super().start()
        graph = approved_video(
            self.config, self.model, {"prompt": "validation"}, self.video_parameters
        )
        kinds = {node["class_type"] for node in graph.values()}
        if self.video_profile.image_mode != "text":
            kinds.add("LoadImage")
        for kind in kinds:
            available = self._json("GET", "/object_info/" + kind)
            if kind not in available:
                raise RuntimeError("Required H3 node is unavailable: " + kind)

    def startup_flags(self):
        p = self.video_profile
        return [
            "--cuda-malloc",
            "--models-directory",
            str(p.models_directory),
            "--preview-method",
            "none",
            "--vram-headroom",
            str(p.vram_headroom_gib),
        ]

    def startup_environment(self):
        p = self.video_profile
        return {
            "PCC_TORCH_ALLOCATOR_MB": str(p.allocator_mb),
            "PCC_WORKING_SET_MB": str(p.working_set_mb),
            "PYTORCH_CUDA_ALLOC_CONF": "backend:cudaMallocAsync",
        }

    def generate(self, data, max_bytes, timeout_seconds=300):
        self._require_listener(self.config.comfyui_port)
        deadline = time.monotonic() + max(1, timeout_seconds)
        graph = approved_video(self.config, self.model, data, self.video_parameters)
        profile = self.video_profile
        prefix = graph[profile.output_node]["inputs"]["filename_prefix"]
        evidence = self.config.work_root / "video-evidence"
        if evidence.is_symlink() or getattr(evidence, "is_junction", lambda: False)():
            raise RuntimeError("Video evidence directory must not be a link")
        evidence.mkdir(exist_ok=True)
        # Retain at most 32 owned evidence directories, including failed attempts.
        old = sorted(
            (p for p in evidence.iterdir() if re.fullmatch(r"[a-f0-9]{32}", p.name)),
            key=lambda p: p.stat().st_mtime,
        )
        for path in old[:-31]:
            if (
                path.is_dir()
                and not path.is_symlink()
                and not getattr(path, "is_junction", lambda: False)()
            ):
                shutil.rmtree(path)
        directory = evidence / uuid.uuid4().hex
        monitor = VideoMonitor(
            self.nvml,
            self.controller.process,
            directory,
            profile,
            self.admission_available_bytes,
        ).start()
        finished = False
        try:
            stage_references(self.staging.name, data.get("images", []))
            for index, _ in enumerate(data.get("images", [])):
                run_tool(
                    [
                        profile.ffmpeg,
                        "-v",
                        "error",
                        "-xerror",
                        "-nostdin",
                        "-protocol_whitelist",
                        "file,pipe",
                        "-i",
                        Path(self.staging.name) / "input" / f"reference-{index}.png",
                        "-frames:v",
                        "1",
                        "-f",
                        "null",
                        "-",
                    ],
                    self.cancelled,
                    deadline,
                )
            response = self._json(
                "POST",
                "/prompt",
                deadline=deadline,
                json={"prompt": graph, "client_id": uuid.uuid4().hex},
            )
            prompt_id = response["prompt_id"]
            if not isinstance(prompt_id, str) or not re.fullmatch(
                r"[a-zA-Z0-9-]{1,64}", prompt_id
            ):
                raise RuntimeError("Invalid video prompt identity")
            while not self.cancelled.is_set():
                monitor.check()
                if time.monotonic() >= deadline:
                    raise RuntimeError("Video generation timed out")
                history = self._json(
                    "GET", "/history/" + prompt_id, deadline=deadline
                ).get(prompt_id)
                if history and history.get("status", {}).get("status_str") == "error":
                    raise RuntimeError("Approved video workflow failed")
                if history and history.get("status", {}).get("completed") is True:
                    output = history.get("outputs", {}).get(profile.output_node, {})
                    entries = output.get("images", []) + output.get("videos", [])
                    if len(entries) != 1:
                        raise RuntimeError(
                            "Video workflow did not produce exactly one MP4"
                        )
                    path = video_path(self.staging.name, entries[0], prefix, max_bytes)
                    summary = monitor.finish()
                    finished = True
                    if summary["error"] or summary["sample_count"] < 2:
                        raise RuntimeError("Resource acceptance sampling failed")
                    metadata = validate_mp4(path, profile, self.cancelled, deadline)
                    with path.open("rb") as file:
                        data_bytes = file.read(max_bytes + 1)
                    if len(data_bytes) > max_bytes:
                        raise RuntimeError("Video grew beyond its artifact limit")
                    summary.update(
                        accepted=True,
                        admission_available_commit_bytes=getattr(
                            self, "admission_available_commit_bytes", None
                        ),
                        gpu_uuid=self.config.comfyui_gpu_device,
                        **self.recovery_record(),
                        pid=getattr(self.process, "pid", None),
                        task_id=getattr(self, "task_id", None),
                        attempt_id=getattr(self, "attempt_id", None),
                        workflow_sha256=profile.workflow_sha256,
                        main_model_sha256=(
                            profile.reference_model_sha256
                            if profile.image_mode == "references"
                            else MAIN_SHA256
                        ),
                        reference_image_count=len(data.get("images", [])),
                        reference_image_sha256=[
                            hashlib.sha256(image_bytes(image)).hexdigest()
                            for image in data.get("images", [])
                        ],
                        image_mode=profile.image_mode,
                        resource_limits=self.resources,
                        allocator_limit_bytes=profile.allocator_mb * 2**20,
                        main_working_set_limit_bytes=profile.working_set_mb * 2**20,
                        vram_headroom_gib=profile.vram_headroom_gib,
                        process_started_at=getattr(self, "process_started_at", None),
                        service_start_to_completion_seconds=time.monotonic()
                        - getattr(self, "process_started", time.monotonic()),
                    )
                    (directory / "summary.json").write_text(
                        json.dumps(summary), encoding="utf-8"
                    )
                    artifacts = [
                        ("video.mp4", data_bytes, "video/mp4"),
                        (
                            "video-metrics.json",
                            (directory / "summary.json").read_bytes(),
                            "application/json",
                        ),
                        (
                            "video-samples.csv",
                            monitor.csv_path.read_bytes(),
                            "text/csv",
                        ),
                    ]
                    if any(len(content) > max_bytes for _, content, _ in artifacts):
                        raise RuntimeError("Video evidence exceeds artifact limit")
                    self._cleanup_completed(prompt_id, deadline)
                    return {
                        "result": {
                            "model": self.model,
                            "seed": graph[profile.seed_node]["inputs"]["noise_seed"],
                            "synthetic": False,
                            **metadata,
                            "resources": summary,
                        },
                        "artifacts": [
                            {
                                "name": name,
                                "data_base64": base64.b64encode(content).decode(),
                                "media_type": mime,
                            }
                            for name, content, mime in artifacts
                        ],
                    }
                self.cancelled.wait(0.2)
            raise RuntimeError("Video generation was cancelled")
        finally:
            if not finished:
                monitor.finish()

    def stop(self):
        try:
            super().stop()
        finally:
            device = getattr(self, "nvml", None)
            if device is not None:
                # generate() owns sampling; release() calls stop after it returns.
                self.nvml = None
                device.close()


def probe_video(config, model):
    """No model generation: check owned runtime, CUDA, hashes and node registry."""
    import logging

    backend = None
    try:
        if config.managed_commit_budget_mb < 36864:
            raise RuntimeError(
                "H3 startup probe needs at least 36864 MiB of approved commit budget"
            )
        backend = ComfyVideoBackend(
            config,
            model,
            {
                "cpu": config.allocatable_cpu,
                "memory_mb": 36864,
                "vram_mb": config.comfyui_video_workflows[model].min_vram_mb,
            },
        )
        backend.video_parameters = VideoParameters().model_dump()
        backend.start()
        return True
    except Exception as exc:
        logging.getLogger("pcc.agent").warning(
            "Video capability not advertised: %s", exc
        )
        return False
    finally:
        if backend is not None:
            backend.stop()  # Never hide unconfirmed process-tree cleanup.
