"""Native embedding contract. Author FubukiHanasaki."""

from concurrent.futures import ThreadPoolExecutor
import time
import uuid
import pytest
from sqlalchemy import select
from conftest import register_node
from pcc_agent.embedding_contract import MODEL, WORKER, prepare_inputs, valid_vectors
from pcc_agent.config import AgentConfig
from pcc_agent import platform
from pcc_agent.embedding_worker import FILES
from pcc_server.models import APIKey, User, Job, JobEvent
from pcc_server.security import digest

TEMPLATE = dict(
    id="hydro",
    name="Hydro",
    kind="ai.embedding",
    worker=WORKER,
    model=MODEL,
    parameters={"profile": "hydro"},
    max_timeout_seconds=25,
    resources={"cpu": 2, "memory_mb": 8192, "vram_mb": 3072},
)
BODY = {
    "input": ["secret statement", "secret solution"],
    "model": MODEL,
    "encoding_format": "float",
}
URL = "/v1/embeddings"


def setup_node(env):
    app, c, admin, _ = env
    assert c.post(
        "/api/v1/admin/templates", headers=admin, json=TEMPLATE
    ).status_code in (200, 201)
    ident, auth, caps = register_node(c, admin)
    caps.update(
        gpu=[{"total_mb": 4096, "used_mb": 0, "free_mb": 4096, "embedding": True}],
        workers=[WORKER],
        isolation=["linux-user-cgroup"],
        managed_available_memory_mb={WORKER: 2048},
    )
    r = c.post(
        "/internal/v1/nodes/heartbeat",
        headers=auth,
        json={"capabilities": caps, "policy": {"mode": "shared"}},
    )
    assert r.status_code == 200
    assert r.json()["services"][0]["config"]["parameters"] == {"profile": "hydro"}
    return auth


def test_preprocessing_limits():
    raw = "\ufeff## 输入\r\ninput\n## 题目描述\nbody\n## 样例\nexclude"
    assert prepare_inputs([raw, "  a\r\nb "], "hydro") == [
        "问题与操作：\nbody\n\n输入对象：\ninput",
        "a\nb",
    ]
    assert prepare_inputs([raw], "plain") == [raw]
    assert prepare_inputs(["\n hello world "], "hydro") == ["hello world"]
    with pytest.raises(OverflowError):
        prepare_inputs(["🐇" * 16001], "hydro")
    for text in [" ", "\x00", "\ud800"]:
        with pytest.raises(ValueError):
            prepare_inputs([text], "plain")
    assert not valid_vectors([[0] * 1024], 1)
    assert not valid_vectors([[True] + [0] * 1023], 1)
    assert not valid_vectors([[float("nan")] * 1024], 1)
    assert not valid_vectors([[1]], 1)


def test_authorization_and_limits(env):
    app, c, admin, _ = env
    assert c.post(URL, json=BODY).status_code == 401
    assert c.post(URL, json=BODY, headers=admin).status_code == 403
    assert (
        c.post(
            "/api/v1/admin/templates",
            headers=admin,
            json={**TEMPLATE, "parameters": {"profile": "other"}},
        ).status_code
        == 422
    )
    assert c.post("/api/v1/admin/templates", headers=admin, json=TEMPLATE).is_success
    assert c.post(URL, json=BODY, headers=admin).status_code == 503
    with app.state.sessions() as db:
        user = User(username="hydro", role="user", password_hash="!")
        db.add(user)
        db.flush()
        for key, scope in [("jobs", "jobs:write"), ("embed", "embeddings:write")]:
            db.add(
                APIKey(
                    user_id=user.id,
                    hash=digest(key, app.state.settings),
                    scopes=[scope],
                    expires_at=time.time() + 300,
                )
            )
        db.commit()
        embed = {"Authorization": "Bearer embed"}
        assert c.post(URL, json=BODY, headers=embed).status_code == 403
        user.grants = {"templates": ["hydro"]}
        db.commit()
        assert c.post(URL, json=BODY, headers=embed).status_code == 503
        assert (
            c.post(URL, json=BODY, headers={"Authorization": "Bearer jobs"}).status_code
            == 403
        )
        assert c.get("/api/v1/jobs", headers=embed).status_code == 403
    for extra in [
        dict(input=[]),
        dict(input=[" "]),
        dict(input=["x"] * 3),
        dict(profile="plain"),
        dict(encoding_format="base64"),
        dict(model="other"),
    ]:
        r = c.post(URL, json={**BODY, **extra}, headers=admin)
        assert r.status_code == 400 and "secret" not in r.text
    for size in (32001, 524289):
        r = c.post(URL, json={**BODY, "input": ["x" * size]}, headers=admin)
        assert r.status_code == 413 and r.json()["error"]["code"] == "INPUT_TOO_LONG"
    r = c.post(
        "/api/v1/jobs",
        headers=admin,
        json={"task_type": "ai.embedding", "template_id": "hydro", "input": BODY},
    )
    assert r.status_code == 400
    with app.state.sessions() as db:
        assert not db.scalar(select(Job))


@pytest.mark.parametrize("too_long", [False, True])
def test_transient_job(env, too_long):
    app, c, admin, _ = env
    node = setup_node(env)
    assert c.get("/v1/models?kind=embedding", headers=admin).json()["data"][0]["online"]
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(c.post, URL, json=BODY, headers=admin)
        payload = c.post(
            "/internal/v1/jobs/claim",
            headers=node,
            json={"wait_seconds": 3, "claim_id": uuid.uuid4().hex},
        ).json()
        assert payload["input"]["texts"] == BODY["input"]
        path = "/internal/v1/jobs/" + payload["job_id"]
        lease = {k: payload[k] for k in ("attempt_id", "lease_token")}
        assert c.post(URL, json=BODY, headers=admin).status_code == 429
        assert c.post(
            path + "/events",
            headers=node,
            json={
                **lease,
                "sequence": 0,
                "message": "secret statement",
                "progress": 0.1,
            },
        ).is_success
        result = {"vectors": [[1] + [0] * 1023, [0, 1] + [0] * 1022], "tokens": 9}
        assert (
            c.post(
                path + "/complete",
                headers=node,
                json={**lease, "result": {"vectors": [], "tokens": 9}},
            ).status_code
            == 422
        )
        if too_long:
            result = {"error": "INPUT_TOO_LONG"}
        for _ in range(2):
            r = c.post(
                path + "/complete", headers=node, json={**lease, "result": result}
            )
            assert r.is_success and "vectors" not in r.text
        response = future.result(5)
    assert not app.state.embeddings
    if too_long:
        assert (
            response.status_code == 422
            and response.json()["error"]["code"] == "INPUT_TOO_LONG"
        )
    else:
        assert response.status_code == 200 and len(response.content) <= 256 * 1024
        for i, row in enumerate(response.json()["data"]):
            assert row["index"] == i and row["embedding"] == result["vectors"][i]
    with app.state.sessions() as db:
        row = db.get(Job, payload["job_id"])
        assert row.input == {} and row.result == (
            {"error": "INPUT_TOO_LONG"} if too_long else {"tokens": 9, "count": 2}
        )
        assert "secret" not in db.scalar(select(JobEvent)).message


def test_cancel_queued(env, monkeypatch):
    from pcc_server import embeddings
    from fastapi import HTTPException

    app, c, admin, _ = env
    node = setup_node(env)

    async def timed_out(*args):
        raise HTTPException(504)

    monkeypatch.setattr(embeddings, "wait_for_job", timed_out)
    assert c.post(URL, headers=admin, json=BODY).status_code == 503
    assert not app.state.embeddings
    assert (
        c.post(
            "/internal/v1/jobs/claim", headers=node, json={"claim_id": uuid.uuid4().hex}
        ).status_code
        == 204
    )
    with app.state.sessions() as db:
        assert db.scalar(select(Job)).status == "cancelled"


def test_agent_config(tmp_path, monkeypatch):
    import sys
    from pcc_agent.gui import toml_config

    gpu = "GPU-" + str(uuid.uuid4())
    kwargs = dict(
        server="https://example.org",
        name="embedding",
        work_root=tmp_path,
        embedding_python=sys.executable,
        embedding_model_dir=str(tmp_path),
        embedding_gpu_device=gpu,
    )
    with pytest.raises(ValueError):
        AgentConfig(**kwargs)
    cfg = AgentConfig(
        **kwargs,
        managed_available_memory_mb={WORKER: 2048},
        managed_commit_budget_mb=8192,
    )
    path = tmp_path / "agent.toml"
    path.write_text(toml_config(cfg.model_dump(mode="json")))
    assert AgentConfig.load(path).embedding_model_dir == str(tmp_path)
    monkeypatch.setattr(platform.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        platform,
        "gpu_metrics",
        lambda: [{"uuid": gpu, "total_mb": 6144, "used_mb": 1024, "free_mb": 4700}],
    )
    assert not platform.discover(cfg, [], True)["workers"]
    for name in FILES:
        (tmp_path / name).touch()
    assert platform.discover(cfg, [], True)["workers"] == [WORKER]
    assert not platform.discover(cfg, [], False)["workers"]
    cfg.embedding_gpu_device = "GPU-" + str(uuid.uuid4())
    assert not platform.discover(cfg, [], True)["workers"]


def test_gpu_reset_with_free_memory_withdraws_embedding_worker(
    env, tmp_path, monkeypatch, caplog
):
    import sys
    from types import SimpleNamespace

    app, client, admin, _ = env
    auth = setup_node(env)
    gpu = "GPU-" + str(uuid.uuid4())
    cfg = AgentConfig(
        server="https://example.org",
        name="embedding",
        work_root=tmp_path,
        embedding_python=sys.executable,
        embedding_model_dir=str(tmp_path),
        embedding_gpu_device=gpu,
        allocatable_vram_mb=3072,
        managed_available_memory_mb={WORKER: 2048},
        managed_commit_budget_mb=8192,
    )
    for name in FILES:
        (tmp_path / name).touch()
    monkeypatch.setattr(platform.platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform.shutil, "which", lambda _: "nvidia-smi")
    output = SimpleNamespace(
        stdout=f"RTX 3060, {gpu}, 6144, 13, 5795, [GPU requires reset], Reset\n"
    )
    monkeypatch.setattr(platform.subprocess, "run", lambda *a, **kw: output)
    caps = platform.discover(cfg, [], True)
    assert caps["available"]["vram_mb"] == 0 and not caps["workers"]
    assert not platform.gpu_metrics()
    assert caplog.text.count("recovery=Reset") == 1
    response = client.post(
        "/internal/v1/nodes/heartbeat",
        headers=auth,
        json={"capabilities": caps, "policy": {"mode": "shared"}},
    )
    assert response.status_code == 200
    assert response.json()["services"][0]["desired_state"] == "stopped"
    assert client.post(URL, json=BODY, headers=admin).status_code == 503
    with app.state.sessions() as db:
        assert db.scalar(select(Job)) is None

    output.stdout = f"RTX 3060, {gpu}, 6144, 13, 5795, P8, None\n"
    assert platform.discover(cfg, [], True)["workers"] == [WORKER]


def test_embedding_admission_uses_selected_gpu(env):
    from pcc_server.models import Node

    app, c, admin, _ = env
    setup_node(env)
    with app.state.sessions() as db:
        node = db.scalar(select(Node))
        caps = node.capabilities
        node.capabilities = {
            **caps,
            "gpu": [
                {"total_mb": 4096, "free_mb": 2200, "embedding": True},
                {"total_mb": 4096, "free_mb": 4096},
            ],
        }
        db.commit()
    r = c.post(URL, json=BODY, headers=admin)
    assert r.status_code == 503
    assert not app.state.embeddings


def test_approved_profile_warm_reuse_and_idle(monkeypatch, tmp_path):
    from pcc_agent.services import ServiceManager, InferenceWorker
    from pcc_agent import embedding
    from types import SimpleNamespace
    import sys

    gpu = "GPU-" + str(uuid.uuid4())
    config = AgentConfig(
        server="https://example.org",
        name="gpu",
        work_root=tmp_path,
        mode="private",
        allocatable_cpu=2,
        allocatable_vram_mb=3072,
        embedding_gpu_device=gpu,
        embedding_model_dir=str(tmp_path),
        embedding_python=sys.executable,
        managed_available_memory_mb={WORKER: 2048},
        managed_commit_budget_mb=8192,
    )
    now = [0]
    manager = ServiceManager(config, clock=lambda: now[0])
    manager.capabilities = {
        "physical": TEMPLATE["resources"],
        "available": TEMPLATE["resources"],
        "allocatable": TEMPLATE["resources"],
        "gpu": [{"embedding": True, "free_mb": 4096}],
        "cpu_load": 1,
        "memory_load": 1,
    }
    commands = [
        dict(
            definition_id="hydro",
            desired_state="auto",
            idle_seconds=60,
            config={
                k: TEMPLATE[k] for k in ("worker", "model", "resources", "parameters")
            },
        )
    ]
    calls = []
    monkeypatch.setattr(
        embedding,
        "EmbeddingBackend",
        lambda *_: SimpleNamespace(
            start=lambda: calls.append("start"),
            unload=lambda: None,
            stop=lambda: calls.append("stop"),
            embed=lambda _: {"result": {"error": "INPUT_TOO_LONG"}},
        ),
    )
    for _ in range(2):
        manager.sync(commands)
        worker = InferenceWorker(
            manager,
            {
                "template": {
                    "id": "hydro",
                    "worker": WORKER,
                    "config": {**commands[0]["config"], "max_timeout_seconds": 25},
                },
                "input": {"texts": ["hello"]},
            },
        )
        assert worker.future.result(2)["result"]["error"] == "INPUT_TOO_LONG"
        worker.close()
        manager.capabilities["gpu"][0]["free_mb"] = 1200
    assert calls == ["start"]
    now[0] = 61
    manager.tick()
    assert calls == ["start", "stop"]
    with pytest.raises(RuntimeError):
        manager.acquire("hydro")
