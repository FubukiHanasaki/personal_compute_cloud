"""Disposable real HTTP UI environment. Author: FubukiHanasaki."""

import base64, json, secrets, time, uuid, threading, os
from pathlib import Path

root = Path(__file__).resolve().parents[1] / os.environ.get("PCC_QA_ROOT", "tmp/ui-qa")
root.mkdir(parents=True, exist_ok=True)
credentials = {
    "username": "FubukiHanasaki",
    "password": secrets.token_urlsafe(24),
    "viewer_password": secrets.token_urlsafe(24),
}
file = root / "credentials.json"
file.write_text(json.dumps(credentials))
file.chmod(0o600)
from pcc_server.app import create_app
from pcc_server.config import Settings
from pcc_server.db import Base
from pcc_server.models import (
    User,
    TaskTemplate,
    Job,
    Node,
    ServiceDefinition,
    ServiceInstance,
    JobAttempt,
    Artifact,
)
from pcc_server.security import hash_password
from pcc_agent.gui import gui_server

settings = Settings(
    _env_file=None,
    environment="development",
    secret=secrets.token_hex(32),
    secure_cookies=False,
    database_url=f"sqlite:///{root / 'qa.sqlite'}",
    storage_root=root / "artifacts",
    web_root=Path(__file__).resolve().parents[1] / "tmp/web-dist",
)
app = create_app(settings)
Base.metadata.drop_all(app.state.engine)
Base.metadata.create_all(app.state.engine)
with app.state.sessions() as db:
    owner = User(
        username=credentials["username"],
        password_hash=hash_password(credentials["password"]),
        role="owner",
    )
    viewer = User(
        username="viewer",
        password_hash=hash_password(credentials["viewer_password"]),
        role="user",
        grants={},
    )
    db.add_all([owner, viewer])
    db.flush()
    for id, name, kind, worker, model in [
        ("stats", "数字统计", "compute.stats", "compute.stats", None),
        ("chat", "本地对话", "ai.chat", "ollama:qwen3:8b", "qwen3:8b"),
        ("image", "图片模型", "ai.image", "comfyui:local-image", "local-image"),
    ]:
        db.add(
            TaskTemplate(
                id=id,
                name=name,
                kind=kind,
                worker=worker,
                public=id == "stats",
                retry_safe=False,
                config={
                    "resources": {"cpu": 2, "memory_mb": 2048, "vram_mb": 0},
                    "max_timeout_seconds": 120,
                    "model": model,
                    "parameters": {
                        "vision": True,
                        "context_length": 8192,
                        "max_tokens": 2048,
                    },
                },
            )
        )
    db.add(
        TaskTemplate(
            id="qa-hydro",
            name="Qwen3 Embedding 0.6B",
            kind="ai.embedding",
            worker="transformers:qa-embedding",
            public=False,
            retry_safe=False,
            config={
                "model": "qa-embedding",
                "parameters": {"profile": "hydro"},
                "resources": {"cpu": 2, "memory_mb": 8192, "vram_mb": 3072},
                "max_timeout_seconds": 25,
            },
        )
    )
    node = Node(
        name="Windows 工作站",
        os="Windows",
        owner_id=owner.id,
        last_seen=time.time(),
        policy={"mode": "shared"},
        local_policy={"mode": "shared"},
        capabilities={
            "gpu": [{"name": "NVIDIA GeForce RTX 3060", "total_mb": 12288}],
            "physical": {"cpu": 16, "memory_mb": 32768, "vram_mb": 12288},
            "allocatable": {"cpu": 4, "memory_mb": 8192, "vram_mb": 8192},
            "available": {"cpu": 16, "memory_mb": 22000, "vram_mb": 10000},
            "managed_commit_budget_mb": 32768,
            "managed_available_memory_mb": {
                "ollama:qwen3:8b": 4096,
                "comfyui:local-image": 4096,
            },
            "cpu_load": 24,
            "memory_load": 33,
            "workers": ["ollama:qwen3:8b", "comfyui:local-image"],
        },
    )
    linux = Node(
        name="Ubuntu 算力节点",
        os="Linux",
        owner_id=owner.id,
        last_seen=time.time(),
        policy={"mode": "shared"},
        local_policy={"mode": "shared"},
        capabilities={
            **node.capabilities,
            "workers": ["compute.stats"],
            "cpu_load": 12,
            "memory_load": 56,
            "available": {"cpu": 12, "memory_mb": 14418, "vram_mb": 3920},
            "managed_available_memory_mb": {},
        },
    )
    db.add(linux)
    db.add(node)
    db.flush()
    viewer.grants = {"view_nodes": [node.id]}
    definition = ServiceDefinition(
        id="chat",
        type="ollama",
        allowed_config={
            "worker": "ollama:qwen3:8b",
            "model": "qwen3:8b",
            "resources": {"cpu": 2, "memory_mb": 2048, "vram_mb": 0},
        },
        idle_policy={"idle_seconds": 300},
    )
    db.add(definition)
    db.flush()
    db.add(
        ServiceInstance(
            definition_id="chat",
            node_id=node.id,
            state="ready",
            desired_state="auto",
            active_requests=0,
        )
    )
    # Stagger historical fixtures for the real rolling aggregate and paging.
    for hour, count in enumerate(
        [4, 7, 8, 6, 10, 14, 12, 7, 5, 3, 0, 1, 0, 1, 3, 4, 6, 10, 9, 13, 11, 6, 4, 2]
    ):
        end = time.time() - (23.5 - hour) * 3600
        for row in range(count):
            failed = hour in (5, 19) and row == 0
            db.add(
                Job(
                    owner_id=owner.id,
                    template_id="stats",
                    task_type="compute.stats",
                    input={"values": [3]},
                    requirements={"cpu": 1, "memory_mb": 256, "vram_mb": 0},
                    request_hash="fixture",
                    timeout_seconds=120,
                    status="failed" if failed else "completed",
                    progress=0 if failed else 1,
                    created_at=end - 9 - row,
                    updated_at=end,
                )
            )
    for i, status in enumerate(
        ["queued", "running", "completed", "failed", "reconciling"]
    ):
        embedding = status == "failed"
        job = Job(
            owner_id=owner.id,
            template_id="qa-hydro" if embedding else "stats",
            task_type="ai.embedding" if embedding else "compute.stats",
            input={} if embedding else {"values": [1, 2, 3]},
            requirements={"cpu": 1, "memory_mb": 256, "vram_mb": 0},
            request_hash="qa",
            timeout_seconds=120,
            status=status,
            error="编码已停止" if embedding else None,
            progress=[0, 0.42, 1, 0.1, 0.68][i],
            result={"sum": 6} if status == "completed" else None,
            created_at=time.time() - 60 + i * 10,
            updated_at=time.time() - 58 + i * 10,
        )
        db.add(job)
        if embedding:
            db.flush()
            attempt = JobAttempt(
                job_id=job.id,
                node_id=linux.id,
                claim_id=uuid.uuid4().hex,
                lease_token_hash="fixture-only",
                lease_expires_at=time.time() + 60,
                deadline=time.time() + 120,
                status="failed",
            )
            db.add(attempt)
            db.flush()
            job.current_attempt_id = attempt.id
    image_job = Job(
        owner_id=owner.id,
        template_id="image",
        task_type="ai.image",
        input={"prompt": "fixture", "size": "512x512"},
        requirements={"cpu": 1, "memory_mb": 256, "vram_mb": 0},
        request_hash="qa-image",
        timeout_seconds=120,
        status="completed",
        progress=1,
        result={"model": "local-image"},
    )
    db.add(image_job)
    db.flush()
    attempt = JobAttempt(
        job_id=image_job.id,
        node_id=node.id,
        claim_id=uuid.uuid4().hex,
        lease_token_hash="fixture-only",
        lease_expires_at=time.time() + 60,
        deadline=time.time() + 120,
        status="completed",
    )
    db.add(attempt)
    db.flush()
    image_job.current_attempt_id = attempt.id
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j2ioAAAAASUVORK5CYII="
    )
    key = uuid.uuid4().hex
    size, sha = app.state.storage.put(key, png)
    db.add(
        Artifact(
            job_id=image_job.id,
            attempt_id=attempt.id,
            owner_id=owner.id,
            key=key,
            name="fixture.png",
            size=size,
            sha256=sha,
            expires_at=time.time() + 3600,
        )
    )
    db.commit()


# Browser fixtures exercise persistence through real HTTP, without model weights.
def finish_browser_chat_fixtures():
    from sqlalchemy import select

    while True:
        time.sleep(0.5)
        with app.state.sessions() as db:
            for job in db.scalars(
                select(Job).where(Job.task_type == "ai.chat", Job.status == "queued")
            ):
                if job.input["messages"][-1][
                    "content"
                ] == "模拟一次失败（界面验收）" and not any(
                    earlier.input["messages"] == job.input["messages"]
                    for earlier in db.scalars(
                        select(Job).where(
                            Job.task_type == "ai.chat", Job.status == "failed"
                        )
                    )
                ):
                    job.status = "failed"
                    job.error = "界面验收：模拟临时推理失败"
                    continue
                job.status = "completed"
                job.progress = 1
                job.result = {
                    "content": "界面验收回复（合成夹具，非真实模型）：消息已保存。"
                }
            db.commit()


threading.Thread(target=finish_browser_chat_fixtures, daemon=True).start()
import uvicorn

with gui_server(
    root / "agent.toml", int(os.environ.get("PCC_QA_GUI_PORT", "8891"))
) as gui:
    (root / "gui-url.json").write_text(json.dumps({"url": gui.url}))
    (root / "gui-url.json").chmod(0o600)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("PCC_QA_PORT", "8890")),
        log_level="warning",
    )
