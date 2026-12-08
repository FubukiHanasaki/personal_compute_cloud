"""Inspect a local H3 API graph and print a reviewed configuration fragment. FubukiHanasaki."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from pcc_agent.config import ComfyVideoWorkflow
from pcc_agent.comfyui_video import approved_video
from types import SimpleNamespace


def prepare(
    file, models, ffprobe, ffmpeg, image_mode="text", model_id="minimax-h3-nvfp4"
):
    with file.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("API 工作流超过 1 MiB")
    graph = json.loads(raw)
    if (
        isinstance(graph, dict)
        and isinstance(graph.get("prompt"), dict)
        and set(graph) <= {"prompt", "client_id"}
    ):
        graph = graph["prompt"]
    if not isinstance(graph, dict) or not all(
        isinstance(n, dict) for n in graph.values()
    ):
        raise ValueError("需要 API 工作流 JSON；不能使用界面工作流 JSON")

    def one(kind):
        ids = [key for key, node in graph.items() if node.get("class_type") == kind]
        if len(ids) != 1:
            raise ValueError("需要一个 " + kind + " 节点")
        return ids[0]

    h3 = one(
        "MiniMaxH3ReferenceToVideo"
        if image_mode == "references"
        else "MiniMaxH3ImageToVideo"
    )
    extra = {}
    if image_mode == "references":
        name = graph[one("UNETLoader")]["inputs"].get("unet_name", "")
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or "ref2v" not in name.lower()
        ):
            raise ValueError(
                "需要独立的 Ref2V 模型，不能复用 FL2VA；文件名不能包含路径"
            )
        checkpoint = models / "diffusion_models" / name
        with checkpoint.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        extra = dict(
            reference_model_name=name,
            reference_model_sha256=digest,
            reference_model_bytes=checkpoint.stat().st_size,
        )
    prompt = graph[h3]["inputs"].get("prompt")
    prompt_node = prompt[0] if isinstance(prompt, list) and len(prompt) == 2 else h3
    profile = ComfyVideoWorkflow(
        image_mode=image_mode,
        **extra,
        file=file.resolve(),
        workflow_sha256=hashlib.sha256(raw).hexdigest(),
        prompt_node=prompt_node,
        seed_node=one("RandomNoise"),
        output_node=one("SaveVideo"),
        models_directory=models.resolve(),
        ffprobe=ffprobe.resolve(),
        ffmpeg=ffmpeg.resolve(),
    )
    config = SimpleNamespace(comfyui_video_workflows={model_id: profile})
    approved_video(
        config, model_id, {"prompt": "validation"}, {"image_mode": image_mode}
    )
    lines = [
        "# Author: FubukiHanasaki",
        "# Merge into agent.toml; do not replace existing identity or policies.",
        f"[comfyui_video_workflows.{json.dumps(model_id)}]",
    ]
    for key, value in profile.model_dump(mode="json").items():
        lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="校验本地 H3 固定档位 API 图，并输出 Agent TOML 配置片段"
    )
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--ffprobe", type=Path, required=True)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    parser.add_argument(
        "--image-mode", choices=["text", "first_last", "references"], default="text"
    )
    parser.add_argument("--model-id", default="minimax-h3-nvfp4")
    args = parser.parse_args()
    try:
        print(
            prepare(
                args.workflow,
                args.models,
                args.ffprobe,
                args.ffmpeg,
                args.image_mode,
                args.model_id,
            ),
            end="",
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.exit(1, "H3 配置未生成：" + str(exc) + "\n")
