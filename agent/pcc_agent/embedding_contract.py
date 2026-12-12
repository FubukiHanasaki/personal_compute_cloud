"""Local Qwen embedding contract. Author FubukiHanasaki."""

import math
from .statement_input import statement_input

MODEL = "Qwen/Qwen3-Embedding-0.6B"
WORKER = "transformers:" + MODEL
TOKEN_LIMIT = 8192
DIM = 1024


def profile_config(params, resources):
    if set(params) - {"profile"} or params.get("profile", "plain") not in (
        "plain",
        "hydro",
    ):
        raise ValueError("向量编码仅支持 plain 或 hydro")
    if resources.vram_mb < 2048:
        raise ValueError("向量编码至少预留 2048 MiB 显存")
    return {"profile": params.get("profile", "plain")}


def prepare_inputs(items, profile):
    if (
        not isinstance(items, list)
        or not 1 <= len(items) <= 2
        or profile not in ("plain", "hydro")
    ):
        raise ValueError
    texts = []
    for i, text in enumerate(items):
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError
        if len(text.encode("utf-16-le")) > 64000:
            raise OverflowError
        if profile == "hydro":
            text = (
                statement_input(text)
                if not i
                else text.replace("\r\n", "\n").replace("\r", "\n").strip()
            )
        if not text.strip():
            raise ValueError
        texts.append(text)
    return texts


def valid_vectors(rows, count):
    return (
        isinstance(rows, list)
        and len(rows) == count
        and all(
            isinstance(row, list)
            and len(row) == DIM
            and all(type(x) in (int, float) and -1 <= x <= 1 for x in row)
            and abs(math.sqrt(sum(x * x for x in row)) - 1) <= 1e-4
            for row in rows
        )
    )
