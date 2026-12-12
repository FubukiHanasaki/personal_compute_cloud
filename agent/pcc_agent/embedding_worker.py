"""Isolated local inference process. Author FubukiHanasaki."""

import hashlib
import json
from pathlib import Path
import socket
import sys
import time

# Qwen/Qwen3-Embedding-0.6B @ 97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3
FILES = {
    "config.json": "b5bf1f51fc45be473a54718cef92448d90a1be001bf9b9a44b8c7f10a19feaa9",
    "model.safetensors": "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    "tokenizer.json": "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
    "tokenizer_config.json": "253153d0738ceb4c668d2eff957714dd2bea0b56de772a9fdccd96cbf517e6a0",
}


def verify_files(root):
    for name, expected in FILES.items():
        with (root / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("Unexpected Qwen model revision")


def load(root, device):
    import torch
    import transformers

    if transformers.__version__ != "4.57.6":
        raise RuntimeError("Unsupported transformers version")
    verify_files(root)
    # Use the exact files even if the local cache also contains other adapters.
    from transformers import Qwen2TokenizerFast, Qwen3Config, Qwen3Model

    tokenizer = Qwen2TokenizerFast.from_pretrained(
        root, local_files_only=True, padding_side="left"
    )
    config = Qwen3Config.from_json_file(str(root / "config.json"))
    model = (
        Qwen3Model.from_pretrained(
            str(root / "model.safetensors"),
            config=config,
            local_files_only=True,
            use_safetensors=True,
            dtype=torch.float16,
            attn_implementation="sdpa",
        )
        .eval()
        .to(device)
    )
    return tokenizer, model


def encode(tokenizer, model, texts, device):
    import torch

    sequences = [
        tokenizer.encode(text, add_special_tokens=True, truncation=False)
        for text in texts
    ]
    count = sum(map(len, sequences))
    if count > 8192:
        return {"error": "INPUT_TOO_LONG"}
    vectors = []
    with torch.inference_mode():
        for ids in sequences:
            total = torch.zeros(1024, dtype=torch.float64, device="cpu")
            for start in range(0, len(ids), 1024):
                part = ids[start : start + 1024]
                x = torch.tensor([part], dtype=torch.long, device=device)
                hidden = (
                    model(input_ids=x, use_cache=False).last_hidden_state[0, -1].float()
                )
                total += torch.nn.functional.normalize(hidden, dim=0).cpu() * len(part)
            vector = torch.nn.functional.normalize(total / len(ids), dim=0).float()
            if not torch.isfinite(vector).all() or vector.norm().item() < 0.99:
                raise ValueError("Invalid vector")
            vectors.append(vector.tolist())
    return {"vectors": vectors, "tokens": count}


def serve(channel, tokenizer, model, device):
    channel.sendall(b'{"ready":true}\n')
    with channel.makefile("rb") as reader:
        while True:
            line = reader.readline(1024 * 1024)
            if not line:
                return
            started = time.monotonic()
            result = encode(tokenizer, model, json.loads(line), device)
            if "vectors" in result:
                result["duration_ms"] = max(
                    1, round((time.monotonic() - started) * 1000)
                )
                result["peak_mb"] = 0
                if device == "cuda":
                    import torch

                    result["peak_mb"] = torch.cuda.max_memory_reserved() // 2**20
            channel.sendall(json.dumps(result, allow_nan=False).encode() + b"\n")
            del line, result


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pcc_agent.managed_exec import gpu_budget

    gpu_budget(int(sys.argv[2]))
    with socket.socket(fileno=0) as channel:
        serve(channel, *load(Path(sys.argv[1]), "cuda"), "cuda")
