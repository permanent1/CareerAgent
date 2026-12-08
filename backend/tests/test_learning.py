from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_research_runtime import runtime  # noqa: F401

from app.db.accounts import Profile, User
from app.db.learning import LearningResource
from app.services import learning_tutor

BASE = "/api/v1/learning"
JD = (
    "职位名称：服务端开发\n任职要求：\n本科及以上学历。\n"
    "熟悉 FastAPI 和 Python3。\n熟悉 Python。\n加分项：\n掌握 Redis。"
)


@pytest.fixture
def learning(runtime, monkeypatch):  # noqa: F811 - imported pytest fixture
    settings, factory, client, _, _, _, owner = runtime
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    with factory.begin() as db:
        db.add(Profile(user_id=owner, school="测试学校"))
    return runtime


def require(response, code=200):
    assert response.status_code == code, response.text
    return response.json()["data"]


def import_job(client, headers, text=JD):
    return require(
        client.post(
            "/api/v1/job-imports",
            headers=headers,
            json={
                "text": text,
                "company_name": "学习验收企业",
                "source_url": f"https://careers.example.org/{uuid4()}",
            },
        ),
        201,
    )


def get_skills(client):
    return {row["code"]: row for row in require(client.get(BASE + "/catalog"))["items"]}


def plan_input(target):
    return {
        **target,
        "title": "用先修顺序学习",
        "weekly_minutes": 180,
        "target_date": (datetime.now(UTC).date() + timedelta(days=21)).isoformat(),
    }


def test_multi_job_graph_normalizes_aliases_and_keeps_optional_source_spans(learning):
    _, _, client, headers, other, other_headers, _ = learning
    first = import_job(client, headers)
    second = import_job(client, headers, "职位名称：数据工程\n任职要求：\n熟悉 PostgreSQL。")
    target = {"job_ids": [first["id"], second["id"]]}
    graph = require(client.post(BASE + "/graph", headers=headers, json=target))
    assert len(graph["sources"]) == 2
    nodes = {item["code"]: item for item in graph["nodes"]}
    assert nodes["python"]["origin"] == "required"
    proof = next(item for item in nodes["python"]["evidence"] if "Python3" in item["excerpt"])
    assert proof["snapshot_id"] == first["current_snapshot_id"]
    assert first["description"][proof["char_start"] : proof["char_end"]] == proof["excerpt"]
    assert nodes["redis"]["origin"] == "preferred"
    assert nodes["network"]["origin"] == "prerequisite" and nodes["network"]["evidence"] == []
    assert any(row["label"] == "学历" for row in graph["qualifications"])
    assert other.post(BASE + "/graph", headers=other_headers, json=target).status_code == 404
    assert (
        client.post(
            BASE + "/graph", headers=headers, json={**target, "direction": "agent"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            BASE + "/graph",
            headers=headers,
            json={"job_ids": [first["id"]], "snapshot_id": second["current_snapshot_id"]},
        ).status_code
        == 404
    )


def test_edit_confirm_and_regenerate_keep_progress_and_owner_scope(learning):
    _, _, client, headers, other, other_headers, _ = learning
    job = import_job(client, headers)
    plan = require(
        client.post(BASE + "/plans", headers=headers, json=plan_input({"job_ids": [job["id"]]})),
        201,
    )
    path = f"{BASE}/plans/{plan['id']}"
    assert other.get(path).status_code == 404
    assert (
        other.patch(
            path, headers=other_headers, json={"expected_version": 1, "confirm": True}
        ).status_code
        == 404
    )
    order = [row["skill"]["id"] for row in plan["items"]]
    positions = {item: index for index, item in enumerate(order)}
    assert all(
        positions[parent] < positions[item["skill"]["id"]]
        for item in plan["items"]
        for parent in item["prerequisites"]
    )
    assert (
        client.patch(
            path, headers=headers, json={"expected_version": 1, "order": order[::-1]}
        ).status_code
        == 422
    )
    code = {row["skill"]["code"]: row["skill"]["id"] for row in plan["items"]}
    confirm = require(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 1,
                "confirm": True,
                "order": [key for key in order if key != code["redis"]],
            },
        )
    )
    assert confirm["status"] == "active" and len(confirm["items"]) == len(order) - 1
    assert (
        client.patch(
            path, headers=headers, json={"expected_version": 1, "archive": True}
        ).status_code
        == 409
    )
    progress_path = f"{BASE}/skills/{code['python']}/progress"
    require(
        client.patch(
            progress_path,
            headers=headers,
            json={
                "expected_version": 0,
                "learning_status": "completed",
                "notes": "已记录复现过程。",
                "self_assessment": "proficient",
            },
        )
    )
    assert (
        client.post(
            path + "/regenerate", headers=headers, json={"expected_version": 2, "confirmed": False}
        ).status_code
        == 422
    )
    draft = require(
        client.post(
            path + "/regenerate", headers=headers, json={"expected_version": 2, "confirmed": True}
        ),
        201,
    )
    assert (
        draft["id"] != plan["id"]
        and draft["parent_plan_id"] == plan["id"]
        and draft["status"] == "draft"
    )
    python = next(row for row in draft["items"] if row["skill"]["code"] == "python")
    assert (
        python["progress"]["learning_status"] == "completed"
        and python["progress"]["notes"] == "已记录复现过程。"
    )
    assert draft["targets"][0]["snapshot_id"] == job["current_snapshot_id"]
    assert python["target_job_ids"] == [job["id"]]


def test_practice_self_assessment_and_explicit_matching_permission(learning):
    _, _, client, headers, other, _, _ = learning
    job = import_job(client, headers)
    path = BASE + "/skills/" + get_skills(client)["python"]["id"]
    skill = require(client.get(path))
    assert all("answer_key" not in row for row in skill["questions"])
    choice = next(item for item in skill["questions"] if item["question_type"] == "single_choice")
    short = next(item for item in skill["questions"] if item["question_type"] == "short_answer")
    match_path = f"/api/v1/jobs/{job['id']}/match"

    def proof():
        return next(
            row
            for row in require(client.post(match_path, headers=headers))["skills"]
            if row["name"] == "Python"
        )["source"]

    state = require(
        client.patch(
            path + "/progress",
            headers=headers,
            json={"expected_version": 0, "learning_status": "completed", "allow_matching": True},
        )
    )
    assert proof() is None
    submission = f"{BASE}/questions/{choice['id']}/attempts"
    assert (
        client.post(
            submission, headers=headers, json={"question_version": 30, "option": 1}
        ).status_code
        == 409
    )
    assert require(
        client.post(submission, headers=headers, json={"question_version": 1, "option": 1}), 201
    )["passed"]
    assert proof() == "practice_completed"
    review = require(
        client.post(
            f"{BASE}/questions/{short['id']}/attempts",
            headers=headers,
            json={"question_version": 1, "text": "按迭代次数和内存分配说明。"},
        ),
        201,
    )
    assert review["passed"] is None and "不自动" in review["feedback"]
    assert require(other.get(path))["recent_attempts"] == []
    assert not require(other.get(path))["progress"]["passed_practice"]
    assert (
        client.patch(
            path + "/progress",
            headers=headers,
            json={"expected_version": state["version"], "learning_status": "completed"},
        ).status_code
        == 409
    )
    fresh = require(client.get(path))["progress"]
    require(
        client.patch(
            path + "/progress",
            headers=headers,
            json={
                "expected_version": fresh["version"],
                "learning_status": "completed",
                "allow_matching": False,
            },
        )
    )
    assert proof() is None


def test_tutor_turns_fallback_and_admin_cycle_rejection(learning, monkeypatch):
    settings, factory, client, headers, other, other_headers, owner = learning
    skills = get_skills(client)
    python = skills["python"]
    path = BASE + "/skills/" + python["id"]
    ticket = require(
        client.post(
            path + "/feedback", headers=headers, json={"message": "请核对这个技能的映射。"}
        ),
        201,
    )
    assert other.get(BASE + "/admin/feedback", headers=other_headers).status_code == 403
    with factory.begin() as db:
        db.get(User, owner).role = "admin"
    assert any(
        row["id"] == ticket["id"]
        for row in require(client.get(BASE + "/admin/feedback", headers=headers))["items"]
    )
    body = {
        "expected_version": python["version"],
        "aliases": python["aliases"],
        "prerequisites": [skills["fastapi"]["id"]],
    }
    response = client.patch(BASE + "/admin/skills/" + python["id"], headers=headers, json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "SKILL_CYCLE"
    require(client.post(f"{BASE}/admin/feedback/{ticket['id']}/resolve", headers=headers))
    thread = require(client.post(path + "/sessions", headers=headers), 201)
    chat = f"{BASE}/tutor/{thread['id']}"
    first = require(
        client.post(
            chat + "/messages",
            headers=headers,
            json={"text": "请先解释实现原理。", "expected_seq": 0},
        )
    )
    assert (
        first["last_seq"] == 2
        and first["messages"][-1]["citations"][0]["title"] == "Python 官方教程"
    )
    assert other.get(chat).status_code == 404

    async def timeout(*args):
        raise TimeoutError()

    settings.learning_tutor_external_enabled = True
    settings.llm_api_base_url = "http://127.0.0.1:1/v1"
    monkeypatch.setattr(learning_tutor, "select_focus", timeout)
    second = require(
        client.post(
            chat + "/messages",
            headers=headers,
            json={
                "text": "继续，做一个实操。",
                "expected_seq": 2,
                "depth": "practice",
                "allow_external_model": True,
            },
        )
    )
    assert second["last_seq"] == 4 and "本地知识库" in second["messages"][-1]["content"]
    assert "工程实操" in second["messages"][-1]["content"]
    assert (
        client.post(
            chat + "/messages", headers=headers, json={"text": "重复一轮", "expected_seq": 2}
        ).status_code
        == 409
    )
    ref = first["messages"][-1]["citations"][0]["url"]
    with factory.begin() as db:
        resource = db.scalar(select(LearningResource).where(LearningResource.url == ref))
        resource.review_status = "pending"
    try:
        assert require(client.get(chat))["messages"][-1]["citations"] == []
        assert require(client.get(path))["guide"]["summary"]
    finally:
        with factory.begin() as db:
            db.scalar(
                select(LearningResource).where(LearningResource.url == ref)
            ).review_status = "approved"
