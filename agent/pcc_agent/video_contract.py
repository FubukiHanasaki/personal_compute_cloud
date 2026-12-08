"""Fixed, locally accepted MiniMax H3 video profile. Author: FubukiHanasaki."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .inference import image_seed, image_bytes

VIDEO_MAX_IMAGES = 9
VIDEO_INPUT_BYTES = 26 * 1024 * 1024


class VideoParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: Literal["minimax-h3-nvfp4-960x544"] = "minimax-h3-nvfp4-960x544"
    width: Literal[960] = 960
    height: Literal[544] = 544
    frames: Literal[243] = 243
    fps: Literal[24] = 24
    steps: Literal[8] = 8
    image_mode: Literal["text", "first_last", "references"] = "text"
    seed: int = Field(default=20261201, ge=0, le=2**53 - 1)


def video_input(data, parameters=None):
    if (
        not isinstance(data, dict)
        or set(data) - {"prompt", "seed", "images"}
        or not isinstance(data.get("prompt"), str)
        or not 1 <= len(data["prompt"]) <= 2000
    ):
        raise ValueError(
            "视频任务仅支持提示词、参考图片和可选种子；画幅、帧数及步数由批准档位固定"
        )
    images = data.get("images", [])
    if not isinstance(images, list) or len(images) > VIDEO_MAX_IMAGES:
        raise ValueError("H3 参考图片最多 9 张")
    if parameters is not None:
        mode = VideoParameters(**parameters).image_mode
        limit = {"text": 0, "first_last": 2, "references": VIDEO_MAX_IMAGES}[mode]
        if len(images) > limit:
            raise ValueError(f"该模型的 {mode} 模式最多接收 {limit} 张参考图片")
    for image in images:
        image_bytes(image)
    image_seed(data.get("seed"), 20261201)
    return data
