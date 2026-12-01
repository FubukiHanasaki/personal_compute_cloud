"""Fixed, locally accepted MiniMax H3 video profile. Author: FubukiHanasaki."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .inference import image_seed


class VideoParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: Literal["minimax-h3-nvfp4-960x544"] = "minimax-h3-nvfp4-960x544"
    width: Literal[960] = 960
    height: Literal[544] = 544
    frames: Literal[243] = 243
    fps: Literal[24] = 24
    steps: Literal[8] = 8
    seed: int = Field(default=20261201, ge=0, le=2**53 - 1)


def video_input(data):
    if (
        not isinstance(data, dict)
        or set(data) - {"prompt", "seed"}
        or not isinstance(data.get("prompt"), str)
        or not 1 <= len(data["prompt"]) <= 2000
    ):
        raise ValueError(
            "视频任务仅支持提示词和可选种子；画幅、帧数及步数由批准档位固定"
        )
    image_seed(data.get("seed"), 20261201)
    return data
