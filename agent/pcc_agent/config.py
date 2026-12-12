from pathlib import Path
import tomllib
from typing import Literal
from urllib.parse import urlparse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .memory import (
    ManagedWorker,
    ManagedThreshold,
    ManagedBudget,
    validate_memory_config,
)

GPU_DEVICE_PATTERN = r"^(?:GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})?$"


class ComfyWorkflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: Path
    prompt_node: str
    latent_node: str
    min_vram_mb: int = Field(default=1024, ge=0)
    sampler_node: str = ""
    negative_prompt_node: str = ""
    image_nodes: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def unique_image_bindings(self):
        if len(self.image_nodes) != len(set(self.image_nodes)):
            raise ValueError("参考图片必须绑定到不同的 LoadImage 节点")
        return self


class ComfyVideoWorkflow(BaseModel):
    """Local administrator approval; never accepted from a task submitter."""

    model_config = ConfigDict(extra="forbid")
    file: Path
    workflow_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    prompt_node: str
    seed_node: str
    output_node: str
    models_directory: Path
    ffprobe: Path
    ffmpeg: Path
    image_mode: Literal["text", "first_last", "references"] = "text"
    # Explicit approval for a distinct Reference checkpoint; never task-controlled.
    reference_model_name: str = Field(
        default="", pattern=r"^(?:[a-zA-Z0-9_.-]+\.safetensors)?$"
    )
    reference_model_sha256: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    reference_model_bytes: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def reference_checkpoint(self):
        if self.image_mode == "references" and (
            not self.reference_model_name
            or not self.reference_model_sha256
            or self.reference_model_bytes <= 0
            or "fl2v" in self.reference_model_name.lower()
            or "ref2v" not in self.reference_model_name.lower()
        ):
            raise ValueError(
                "Reference 模式需要独立批准的 Ref2V 模型文件、大小和 SHA256，不能复用 FL2VA 权重"
            )
        return self

    min_vram_mb: int = Field(default=16384, ge=16384, le=1048576)
    vram_headroom_gib: float = Field(default=24.0, ge=0, le=128)
    allocator_mb: int = Field(default=12288, ge=1024, le=12288)
    working_set_mb: int = Field(default=12288, ge=1024, le=12288)
    # Acceptance ceilings, not commit limits or allocator sizes.
    peak_vram_mb: int = Field(default=16384, ge=1024, le=16384)
    peak_working_set_mb: int = Field(default=16384, ge=1024, le=16384)


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    server: str
    name: str = Field(min_length=1, max_length=80)
    credential_file: Path = Path("tmp/agent-credential.json")
    work_root: Path = Path("tmp/agent")
    mode: str = "maintenance"
    allowed_users: list[str] = []
    allocatable_cpu: float = Field(default=1, ge=0.1)
    allocatable_memory_mb: int = Field(default=512, ge=256)
    managed_commit_budget_mb: ManagedBudget = 0
    managed_available_memory_mb: dict[ManagedWorker, ManagedThreshold] = Field(
        default_factory=dict, max_length=32
    )
    allocatable_vram_mb: int = Field(default=0, ge=0)
    max_cpu_load: float = Field(default=85, ge=1, le=100)
    max_memory_load: float = Field(default=90, ge=1, le=100)
    heartbeat_seconds: int = Field(default=10, ge=1, le=30)
    enable_compute: bool = False
    enable_synthetic_ai: bool = False
    allow_development_http: bool = False
    ca_file: Path | None = None
    windows_worker_runtime: Path | None = None
    # Administrator-selected local managed backend settings; never sent by a user.
    ollama_executable: str = ""
    ollama_models: list[str] = []
    ollama_model_root: Path = Path("tmp/ollama-models")
    ollama_port: int = Field(default=11435, ge=1024, le=65535)
    ollama_gpu_device: str = Field(default="", pattern=GPU_DEVICE_PATTERN)
    ollama_vram_mb: int = Field(default=0, ge=0)
    comfyui_python: str = ""
    comfyui_script: str = ""
    comfyui_port: int = Field(default=8189, ge=1024, le=65535)
    comfyui_gpu_device: str = Field(default="", pattern=GPU_DEVICE_PATTERN)
    comfyui_workflows: dict[str, ComfyWorkflow] = Field(default_factory=dict)
    comfyui_video_workflows: dict[str, ComfyVideoWorkflow] = Field(
        default_factory=dict, max_length=8
    )
    embedding_python: str = ""
    embedding_model_dir: str = ""
    embedding_gpu_device: str = Field(default="", pattern=GPU_DEVICE_PATTERN)
    ninfer_executable: str = ""
    ninfer_models: dict[str, Path] = Field(default_factory=dict, max_length=32)
    ninfer_port: int = Field(default=8089, ge=1024, le=65535)
    ninfer_gpu_device: str = Field(default="", pattern=GPU_DEVICE_PATTERN)
    ninfer_vram_mb: int = Field(default=0, ge=0)
    service_idle_seconds: int = Field(default=300, ge=1)

    @model_validator(mode="after")
    def validate_config(self):
        workers = []
        if (
            self.embedding_python
            or self.embedding_model_dir
            or self.embedding_gpu_device
        ):
            from .embedding_contract import WORKER

            if not (
                Path(self.embedding_python).is_absolute()
                and Path(self.embedding_model_dir).is_absolute()
                and self.embedding_gpu_device
            ):
                raise ValueError(
                    "向量服务需要 Python 和模型目录的绝对路径以及 GPU UUID"
                )
            workers.append(WORKER)
        if self.ollama_executable:
            workers.extend("ollama:" + m for m in self.ollama_models)
        if self.comfyui_python and self.comfyui_script:
            workers.extend(
                "comfyui:" + m
                for m in (*self.comfyui_workflows, *self.comfyui_video_workflows)
            )
        if set(self.comfyui_workflows) & set(self.comfyui_video_workflows):
            raise ValueError("图片与视频工作流 ID 不能重复")
        if self.ninfer_executable:
            workers.extend("ninfer:" + m for m in self.ninfer_models)
        validate_memory_config(
            workers, self.managed_commit_budget_mb, self.managed_available_memory_mb
        )
        parsed = urlparse(self.server)
        if not parsed.hostname or (
            parsed.port is not None and not 1 <= parsed.port <= 65535
        ):
            raise ValueError("Server origin must include a valid hostname and port")
        if (
            parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError("Server must be a clean origin URL")
        if parsed.scheme != "https" and not (
            self.allow_development_http
            and parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("HTTPS required; development HTTP is limited to loopback")
        if self.version != 1 or self.mode not in {
            "shared",
            "private",
            "reserved",
            "maintenance",
            "offline",
        }:
            raise ValueError("Unsupported configuration version or mode")
        return self

    @classmethod
    def load(cls, path):
        with open(path, "rb") as file:
            config = cls(**tomllib.load(file))
        root = Path(path).resolve().parent
        for key in ("credential_file", "work_root", "ollama_model_root"):
            value = getattr(config, key)
            if not value.is_absolute():
                setattr(config, key, root / value)
        for key in ("ca_file", "windows_worker_runtime"):
            value = getattr(config, key)
            if value is not None and not value.is_absolute():
                setattr(config, key, root / value)
        config.ninfer_models = {
            key: value if value.is_absolute() else root / value
            for key, value in config.ninfer_models.items()
        }
        for workflow in config.comfyui_workflows.values():
            if not workflow.file.is_absolute():
                workflow.file = root / workflow.file
        for workflow in config.comfyui_video_workflows.values():
            for key in ("file", "models_directory", "ffprobe", "ffmpeg"):
                value = getattr(workflow, key)
                if not value.is_absolute():
                    setattr(workflow, key, root / value)
        return config
