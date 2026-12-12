"""Single-GPU embedding service over an inherited socket. Author FubukiHanasaki."""

import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import threading
import uuid
from .embedding_contract import MODEL, TOKEN_LIMIT, prepare_inputs, valid_vectors
from .embedding_worker import FILES
from .managed_process import environment, ManagedProcess


def supported(config):
    return (
        platform.system() == "Linux"
        and bool(config.embedding_python)
        and Path(config.embedding_python).is_file()
        and os.access(config.embedding_python, os.X_OK)
        and all((Path(config.embedding_model_dir) / name).is_file() for name in FILES)
    )


class EmbeddingBackend:
    def __init__(self, config, model, resources):
        if model != MODEL or not supported(config) or resources["vram_mb"] < 2048:
            raise ValueError("Embedding not configured")
        self.config = config
        self.resources = resources
        self.controller = ManagedProcess(resources, "pcc-worker-" + uuid.uuid4().hex)
        self.lock = threading.Lock()
        self.channel = None
        self.stopped = False

    def recovery_record(self):
        return self.controller.recovery_record()

    def start(self):
        from .platform import gpu_metrics

        cfg = self.config
        gpu = next(
            (g for g in gpu_metrics() if g["uuid"] == cfg.embedding_gpu_device), None
        )
        if not gpu or gpu["free_mb"] < self.resources["vram_mb"]:
            raise RuntimeError("Approved GPU unavailable")
        env = {
            **environment(cfg, cfg.embedding_python),
            "CUDA_VISIBLE_DEVICES": cfg.embedding_gpu_device,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "OMP_NUM_THREADS": str(max(1, int(self.resources["cpu"]))),
            "TMPDIR": str(cfg.work_root),
        }
        with self.lock:
            if self.stopped:
                raise RuntimeError("Service stopped")
            self.channel, child = socket.socketpair()
            self.channel.settimeout(25)
            with child:
                self.controller.start(
                    [
                        cfg.embedding_python,
                        "-I",
                        "-B",
                        str(Path(__file__).with_name("embedding_worker.py")),
                        cfg.embedding_model_dir,
                        str(self.resources["vram_mb"]),
                    ],
                    env,
                    subprocess.DEVNULL,
                    cwd=cfg.work_root,
                    stdin=child,
                )
        if self._read() != {"ready": True}:
            raise RuntimeError("Model startup failed")

    def _read(self):
        data = bytearray()
        while len(data) <= 65536:
            block = self.channel.recv(8192)
            if not block:
                break
            data.extend(block)
            if data.endswith(b"\n"):
                return json.loads(data)
        raise RuntimeError("Embedding worker unavailable")

    def embed(self, items):
        texts = prepare_inputs(items, self.parameters["profile"])
        self.channel.sendall(json.dumps(texts, ensure_ascii=False).encode() + b"\n")
        result = self._read()
        if result != {"error": "INPUT_TOO_LONG"} and (
            not valid_vectors(result.get("vectors"), len(texts))
            or not 1 <= result["tokens"] <= TOKEN_LIMIT
        ):
            raise RuntimeError("Invalid worker response")
        return {"result": result}

    def unload(self):
        pass

    def stop(self):
        with self.lock:
            self.stopped = True
            if self.channel is not None:
                self.channel.close()
            self.controller.stop()
