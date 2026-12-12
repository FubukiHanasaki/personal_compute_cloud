"""Synchronous, single-control-process embeddings. Author FubukiHanasaki."""

import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from pcc_agent.embedding_contract import MODEL, prepare_inputs
from .ai import find_model, wait_for_job
from .db import get_db, transaction
from .jobs import Submit, submit_job, scheduling_state, ineligible_reason, TERMINAL
from .models import Job, Node
from .schemas import Strict
from .security import current_user, require_scope

router = APIRouter()


class EmbeddingRequest(Strict):
    model: Literal[MODEL]
    input: list[str]
    encoding_format: Literal["float"] = "float"


@dataclass
class Ticket:
    node_id: str
    inputs: list[str]
    deadline: float
    vectors: list | None = None


def enqueue(state, db, user, body, deadline):
    job_id = None
    try:
        with transaction(db):
            try:
                template = find_model(db, body.model, "ai.embedding", user)
            except HTTPException as exc:
                raise HTTPException(403, "模型未授权或不可用") from exc
            candidate = SimpleNamespace(
                owner_id=user.id, requirements=template.config["resources"]
            )
            used, counts, reclaimable, stopped = scheduling_state(db)
            busy = False
            reserved = {t.node_id for t in tuple(state.embeddings.values())}
            nodes = sorted(
                db.scalars(select(Node)),
                key=lambda n: (
                    n.policy.get("mode") != "shared"
                    or n.local_policy.get("mode") != "shared"
                ),
            )
            for node in nodes:
                if (node.id, template.id) in stopped:
                    continue
                reason = ineligible_reason(
                    node,
                    candidate,
                    template,
                    state.settings,
                    used[node.id],
                    counts[node.id],
                    reclaimable,
                )
                if reason == "节点并发额度已满" or (not reason and node.id in reserved):
                    busy = True
                    continue
                if reason:
                    continue
                job = submit_job(
                    db,
                    Submit(
                        task_type="ai.embedding",
                        template_id=template.id,
                        input={},
                        timeout_seconds=min(25, template.config["max_timeout_seconds"]),
                    ),
                    user,
                    state.settings,
                    ephemeral=True,
                )
                job_id = job.id
                state.embeddings[job_id] = Ticket(node.id, body.input, deadline)
                break
            else:
                if busy:
                    raise HTTPException(429, "编码节点繁忙，请稍后再试")
                raise HTTPException(503, "没有可用的向量编码节点")
        return job_id
    except BaseException:
        if job_id:
            state.embeddings.pop(job_id, None)
        raise


def discard(state, job_id):
    state.embeddings.pop(job_id, None)
    with state.sessions() as db, transaction(db):
        job = db.get(Job, job_id)
        if job and job.status not in TERMINAL:
            job.status = "cancelled" if job.status == "queued" else "cancel_requested"
            job.updated_at = time.time()


@router.post("/v1/embeddings")
async def embeddings(
    body: EmbeddingRequest,
    request: Request,
    user=Depends(current_user),
    db=Depends(get_db),
):
    require_scope(request, "embeddings:write")
    try:
        prepare_inputs(body.input, "plain")
    except OverflowError:
        raise HTTPException(413, "每段最多 32000 个 UTF-16 代码单元")
    except ValueError:
        raise HTTPException(400, "需要一至两段有效的非空文本")
    state = request.app.state
    deadline = time.monotonic() + 25
    job_id = await run_in_threadpool(enqueue, state, db, user, body, deadline)
    try:
        try:
            result = (await wait_for_job(request, job_id, deadline - time.monotonic()))[
                "result"
            ]
        except HTTPException as exc:
            raise HTTPException(503, "编码失败或等待超时") from exc
        if result.get("error") == "INPUT_TOO_LONG":
            raise HTTPException(422, "合计超过 8192 个词元，请精简输入")
        rows = state.embeddings[job_id].vectors
        if rows is None:
            raise HTTPException(503, "未收到有效向量")
        return {
            "object": "list",
            "model": MODEL,
            "data": [
                {"object": "embedding", "index": i, "embedding": v}
                for i, v in enumerate(rows)
            ],
            "usage": {
                "prompt_tokens": result["tokens"],
                "total_tokens": result["tokens"],
            },
        }
    finally:
        await run_in_threadpool(discard, state, job_id)
