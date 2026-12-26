"""Dashboard data and job detail boundaries. Author: FubukiHanasaki."""

import time
from pcc_server.models import APIKey, Job, JobAttempt, Node, TaskTemplate, User
from pcc_server.security import digest


def test_activity_and_node_visibility(env):
    app, client, auth, owner = env
    endpoint = "/api/v1/jobs/activity"
    assert client.get(endpoint).status_code == 401
    assert client.get(endpoint + "?period=30d", headers=auth).status_code == 422
    assert client.get(endpoint, headers=auth).json()["average_seconds"] is None
    now = time.time()
    with app.state.sessions() as db:
        user = User(username="reader", role="user", password_hash="unused")
        node = Node(name="Private", os="Linux", owner_id=owner)
        db.add_all(
            [
                user,
                node,
                TaskTemplate(
                    id="stats",
                    name="Stats",
                    kind="compute.stats",
                    worker="compute.stats",
                    config={},
                    retry_safe=False,
                ),
            ]
        )
        db.flush()
        for name, uid, scopes in [
            ("read", user.id, ["jobs:read"]),
            ("limited", owner, ["jobs:read"]),
            ("write", owner, ["jobs:write"]),
        ]:
            db.add(
                APIKey(
                    user_id=uid,
                    hash=digest(name, app.state.settings),
                    scopes=scopes,
                    expires_at=now + 600,
                )
            )

        def add(uid, age, status):
            job = Job(
                owner_id=uid,
                template_id="stats",
                task_type="compute.stats",
                input={},
                requirements={},
                request_hash="test",
                timeout_seconds=120,
                status=status,
                created_at=now - age - 5,
                updated_at=now - age,
            )
            db.add(job)
            return job

        for i in range(35):
            add(owner, 60 + i, "completed")
        add(owner, 60, "cancelled")
        add(owner, 90000, "failed")
        add(owner, 700000, "failed")
        job = add(user.id, 4500, "failed")
        db.flush()
        attempt = JobAttempt(
            job_id=job.id,
            node_id=node.id,
            claim_id="activity-test",
            lease_token_hash="unused",
            lease_expires_at=now,
            deadline=now,
            status="failed",
        )
        db.add(attempt)
        db.flush()
        job.current_attempt_id = attempt.id
        node_id = node.id
        detail = "/api/v1/jobs/" + job.id
        db.commit()
    read = {"Authorization": "Bearer read"}
    assert (
        client.get(endpoint, headers={"Authorization": "Bearer write"}).status_code
        == 403
    )
    data = client.get(endpoint, headers=auth).json()
    assert len(data["buckets"]) == 24 and data["seconds"] == 3600
    assert data["average_seconds"] == 5
    assert data["buckets"][-1] == {"completed": 35, "failed": 0}
    assert data["buckets"][-2] == {"completed": 0, "failed": 1}
    week = client.get(endpoint + "?period=7d", headers=auth).json()
    assert len(week["buckets"]) == 7 and week["seconds"] == 86400
    assert sum(row["failed"] for row in week["buckets"]) == 2
    assert (
        sum(
            sum(row.values())
            for row in client.get(endpoint, headers=read).json()["buckets"]
        )
        == 1
    )
    assert client.get(detail, headers=auth).json()["node_id"] == node_id
    for headers in (read, {"Authorization": "Bearer limited"}):
        response = client.get(detail, headers=headers)
        assert response.status_code == 200 and "node_id" not in response.json()
