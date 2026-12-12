"""Offline Linux/CUDA check using the approved Agent configuration. FubukiHanasaki."""

import argparse
import json
import math
import os
from pathlib import Path
import time
import zipfile

from pcc_agent.config import AgentConfig
from pcc_agent.embedding_contract import MODEL, WORKER, prepare_inputs
from pcc_agent.embedding_worker import verify_files
from pcc_agent.platform import discover
from pcc_agent.services import ServiceManager


def reference(path):
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as bundle:
            if bundle.getinfo("reference.json").file_size > 262144:
                raise ValueError("参考样本过大")
            sample = json.loads(bundle.read("reference.json"))
    else:
        sample = json.loads(path.read_text("utf-8"))
    if sample["model"] != MODEL or prepare_inputs([sample["raw"]], "hydro") != [
        sample["encoded_text"]
    ]:
        raise ValueError("题面预处理或模型不匹配")
    return sample


def main():
    parser = argparse.ArgumentParser(
        description="离线核对 Hydro 配置和权重。加 --run 时实际使用 GPU。"
    )
    parser.add_argument("--config", default="agent.toml")
    parser.add_argument(
        "--reference", type=Path, required=True, help="Hydro 接入 ZIP 或 reference.json"
    )
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if os.name != "posix" or os.geteuid() == 0:
        raise SystemExit("请用 Ubuntu 普通账户运行")
    sample = reference(args.reference)
    config = AgentConfig.load(args.config)
    config.work_root.mkdir(parents=True, exist_ok=True)
    caps = discover(config, [])
    if WORKER not in caps["workers"]:
        raise SystemExit("请检查 Linux 用户级 cgroup、GPU UUID、解释器和模型文件")
    verify_files(Path(config.embedding_model_dir))
    gpu = next(g for g in caps["gpu"] if g.get("embedding"))
    print(
        f"模型摘要及题面预处理通过。{gpu['name']} 空闲 {gpu['free_mb']} MiB，预设需要 3072 MiB。"
    )
    if not args.run:
        return
    if (
        config.mode in {"maintenance", "offline"}
        or (config.work_root / "active-attempt.json").exists()
    ):
        raise SystemExit("当前节点处于维护、离线或任务执行状态")
    manager = ServiceManager(config)
    manager.capabilities = caps
    manager.sync(
        [
            {
                "definition_id": "check",
                "config": {
                    "worker": WORKER,
                    "model": MODEL,
                    "resources": {"cpu": 2, "memory_mb": 8192, "vram_mb": 3072},
                    "parameters": {"profile": "hydro"},
                },
                "desired_state": "auto",
                "idle_seconds": 600,
            }
        ]
    )
    try:
        for label in ("冷启动", "已加载"):
            started = time.monotonic()
            service = manager.acquire("check")
            try:
                backend = manager.ready(service)
                output = backend.embed([sample["raw"]])["result"]
                vector = output["vectors"][0]
                ref = sample["embedding"]
                score = sum(a * b for a, b in zip(vector, ref, strict=True)) / (
                    math.hypot(*vector) * math.hypot(*ref)
                )
                if not score >= 0.999:
                    raise SystemExit("参考余弦未达标")
                print(
                    f"{label} {time.monotonic() - started:.3f} s，参考余弦 {score:.7f}，Torch 保留显存峰值 {output['peak_mb']} MiB"
                )
            finally:
                manager.release(service)
    finally:
        manager.stop_all()


if __name__ == "__main__":
    main()
