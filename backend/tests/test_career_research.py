import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from test_research_runtime import RUNS, payloads, run_async, runtime, state  # noqa: F401

from app.agent_engine import checkpoints
from app.agent_engine.research_graph import ResearchFlow
from app.agent_engine.research_plan import local_plan, validate_plan
from app.db.accounts import Profile
from app.db.jobs import JobEvidence
from app.db.research import ClaimEvidence, ResearchReport, ResearchRun
from app.domain.research import ModelFailure, ResearchFailure
from app.integrations.llm_gateway import ModelGateway
from app.services import research
from app.workers.runtime import run_delivery


@pytest.fixture
def workflow(runtime, monkeypatch):  # noqa: F811 - imported pytest fixture
    settings, factory, client, _, _, _, owner = runtime
    settings.research_daily_run_limit = 10
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    with factory.begin() as db:
        db.add(Profile(user_id=owner, education_level="bachelor", graduation_year=2027))
    return runtime


def create_job(client, headers, company, degree="本科", title="服务端工程师", source=None):
    response = client.post(
        "/api/v1/job-imports",
        headers=headers,
        json={
            "company_name": company,
            "source_url": source or f"https://recruit.example.org/job/{uuid4()}",
            "text": (
                f"职位名称：{title}\n工作地点：上海\n岗位职责：\n- 建设 Python 服务\n"
                f"任职要求：\n- {degree}及以上学历\n- 熟悉 Python 和 Redis"
            ),
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


def deliver(settings, factory, run_id):
    async def execute():
        await checkpoints.initialize(settings)
        await run_delivery(
            {"settings": settings, "factory": factory, "worker_id": "research-test"}, run_id, 1
        )

    run_async(execute())


def test_autonomous_team_publishes_grounded_messages_with_real_domain_tools(workflow, monkeypatch):
    import json
    from decimal import Decimal

    from app.integrations import llm_gateway

    settings, factory, client, headers, other, _, _ = workflow
    settings.llm_api_base_url = "https://model.example.test/v1"
    settings.llm_model_id = "test-tool-model"
    settings.llm_input_usd_per_million = Decimal("0")
    settings.llm_output_usd_per_million = Decimal("0")
    settings.research_max_model_tokens = 200_000
    job = create_job(client, headers, "自主研究测试")
    count = 0

    async def provider(_settings, _http, body, **_kwargs):
        nonlocal count
        count += 1
        payload = json.loads(body)
        if "tools" not in payload:
            ctx = json.loads(payload["messages"][-1]["content"])
            completed = set(ctx["completed"])
            roles = (
                ["discovery"]
                if "discovery" not in completed
                else ["analysis", "matching"]
                if "analysis" not in completed
                else ["observer"]
            )
            message = {
                "content": json.dumps(
                    {"assignments": [{"role": role, "goal": "核对岗位原文证据"} for role in roles]}
                )
            }
        else:
            messages = payload["messages"]
            tool_names = {spec["function"]["name"] for spec in payload["tools"]}
            role_tool = next(
                name
                for name in ("job_search", "job_evidence_stats", "match_jobs", "verify_sources")
                if name in tool_names
            )
            results = [m for m in messages if m["role"] == "tool"]
            args = {}
            if not results:
                name = role_tool
            elif role_tool == "verify_sources" and len(results) == 1:
                context = json.loads(messages[1]["content"])
                name = "send_message"
                args = {
                    "recipient": "supervisor",
                    "summary": "岗位原文要求 Python 服务开发。",
                    "evidence_ids": [context["evidence"][0]["id"]],
                }
            else:
                name = "finish_task"
            message = {
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{count}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ],
            }
        return (
            200,
            f"request_{count}",
            json.dumps(
                {
                    "usage": {"prompt_tokens": 20, "completion_tokens": 20},
                    "choices": [{"message": message}],
                }
            ).encode(),
        )

    monkeypatch.setattr(llm_gateway, "read_chat_response", provider)
    response = client.post(
        RUNS,
        headers={**headers, "Idempotency-Key": uuid4().hex},
        json={
            "question": "研究岗位原文与技能证据",
            "job_ids": [job["id"]],
            "include_profile": True,
            "allow_external_model": True,
            "allow_agent_reasoning": True,
        },
    )
    assert response.status_code == 202, response.text
    accepted = response.json()["data"]
    deliver(settings, factory, accepted["run_id"])
    assert state(client, accepted["run_id"])["status"] == "succeeded", state(
        client, accepted["run_id"]
    )
    report = client.get(accepted["status_url"] + "/report").json()["data"]
    assert report["agent_collaboration"]["mode"] == "autonomous"
    assert report["agent_collaboration"]["rounds"] == 3
    assert report["model_id"] == "test-tool-model"
    known = {row["id"] for row in report["evidence"]}
    messages = report["agent_collaboration"]["messages"]
    assert messages and all(set(m["evidence_ids"]) <= known for m in messages)
    assert any(row["key"].startswith("team-") for row in report["findings"])
    assert other.get(accepted["status_url"] + "/report").status_code == 404


def test_plan_validates_cycles_scope_and_tool_allowlist():
    plan = local_plan(True)
    validate_plan(plan, True, 3)
    with pytest.raises(ResearchFailure, match="INVALID_PLAN_COVERAGE"):
        validate_plan(plan, False, 3)
    plan.tasks[0].depends_on = ["analysis"]
    with pytest.raises(ResearchFailure, match="INVALID_PLAN_CYCLE"):
        validate_plan(plan, True, 3)
    plan.tasks[0].depends_on = []
    plan.tasks[1].tool_allowlist = ["run_sql"]
    with pytest.raises(ResearchFailure, match="INVALID_PLAN_TOOL_OR_DEPENDENCY"):
        validate_plan(plan, True, 3)


def test_comparison_report_references_original_versions_and_checks_ownership(workflow):
    settings, factory, client, headers, other, other_headers, owner = workflow
    first = create_job(client, headers, "样例甲")
    second = create_job(client, headers, "样例乙", degree="硕士")
    unrelated = create_job(other, other_headers, "另一账户企业")
    question = "对比两家企业的任职要求和技术栈。"
    body = {
        "kind": "research",
        "question": question,
        "include_profile": True,
        "job_ids": [first["id"], second["id"]],
        "requested_output": "job_comparison",
    }
    assert (
        client.post(RUNS, headers=headers, json={**body, "job_ids": [unrelated["id"]]}).status_code
        == 404
    )
    batch = {**headers, "Idempotency-Key": uuid4().hex}
    assert client.post(RUNS, headers=headers, json={**body, "scope": "public"}).status_code == 404
    response = client.post(RUNS, headers=batch, json=body)
    assert response.status_code == 202, response.text
    accepted = response.json()["data"]
    path = accepted["status_url"]
    assert (
        client.post(RUNS, headers=batch, json={**body, "question": "修改后的研究目标"}).status_code
        == 409
    )
    assert other.get(path + "/sources").status_code == 404
    assert other.get(path + "/report").status_code == 404
    assert other.post(path + "/retry", headers=other_headers).status_code == 404
    assert client.post(path + "/retry", headers=headers).status_code == 409
    deliver(settings, factory, accepted["run_id"])
    assert state(client, accepted["run_id"])["status"] == "succeeded", state(
        client, accepted["run_id"]
    )
    result = client.get(path + "/report")
    assert result.status_code == 200, result.text
    report = result.json()["data"]
    assert {row["company"] for row in report["sources"]} == {"样例甲", "样例乙"}
    skills = {item["skill"]: item for item in report["skills"]}
    assert skills["Python"]["job_count"] == skills["Python"]["company_count"] == 2
    assert {item["eligibility"] for item in report["matches"]} == {"eligible", "ineligible"}
    assert report["decision"]["profile_used"] is True
    assert {item["recommendation"] for item in report["decision"]["jobs"]} == {
        "verify_first",
        "deprioritize",
    }
    assert report["decision"]["actions"]
    assert any(item["key"] == "degree-comparison" for item in report["findings"])
    known = {item["id"] for item in report["evidence"]}
    assert all(
        item["evidence_ids"] and set(item["evidence_ids"]) <= known for item in report["findings"]
    )
    assert state(client, accepted["run_id"])["report_id"] == report["id"]
    with factory() as db:
        assert db.scalar(select(ClaimEvidence).limit(1)) is not None
    quoted = report["evidence"][0]
    original = client.get(
        f"/api/v1/jobs/{quoted['job_id']}/snapshots/{quoted['snapshot_id']}", headers=headers
    )
    assert (
        original.status_code == 200 and quoted["excerpt"] in original.json()["data"]["description"]
    )
    update = create_job(client, headers, "样例甲", degree="博士", source=first["source_url"])
    assert (
        first["id"] == update["id"]
        and first["current_snapshot_id"] != update["current_snapshot_id"]
    )
    recorded = client.get(path + "/report").json()["data"]
    assert first["current_snapshot_id"] in {item["snapshot_id"] for item in recorded["sources"]}
    with factory.begin() as db:
        profile = db.scalar(select(Profile).where(Profile.user_id == owner))
        profile.profile_version += 1
    stale = client.get(path + "/report").json()["data"]
    assert stale["matches"] == [] and stale["decision"] is None
    assert "旧版个人投递建议已隐藏" in stale["summary"]
    event_rows = payloads(client.get(accepted["events_url"], headers={"Last-Event-ID": "1"}))
    assert set(item["stage"] for item in event_rows if item["stage"]) == {
        "queue",
        "context",
        "plan",
        "discovery",
        "analysis",
        "observer",
        "report",
    }
    assert event_rows[-1]["type"] == "run_succeeded"
    retry = client.post(path + "/retry", headers={**headers, "Idempotency-Key": uuid4().hex})
    assert retry.status_code == 202 and retry.json()["data"]["run_id"] != accepted["run_id"]
    assert state(client, retry.json()["data"]["run_id"])["parent_run_id"] == accepted["run_id"]
    quick = client.post(
        "/api/v1/research/answer",
        headers=headers,
        json={"job_id": first["id"], "question": "岗位有哪些工作职责？"},
    )
    assert (
        quick.status_code == 200
        and quick.json()["data"]["evidence"][0]["field"] == "responsibilities"
    )
    with factory.begin() as db:
        db.get(JobEvidence, UUID(quoted["id"])).review_status = "rejected"
    assert client.get(path + "/report").status_code == 409


def test_model_timeout_and_limited_search_followup(workflow, monkeypatch):
    settings, factory, client, headers, _, _, _ = workflow
    company = "补查测试" + uuid4().hex[:10]
    job = create_job(client, headers, company)

    async def timeout(*args, **kwargs):
        raise ModelFailure("MODEL_TIMEOUT")

    monkeypatch.setattr(ModelGateway, "structured_output", timeout)
    response = client.post(
        RUNS,
        headers=headers,
        json={
            "question": "请研究后端岗位的任职条件。",
            "companies": [company],
            "allow_external_model": True,
        },
    )
    assert response.status_code == 202, response.text
    accepted = response.json()["data"]
    settings = settings.model_copy(
        update={"llm_api_base_url": "http://127.0.0.1:1/v1", "llm_model_id": "fixture"}
    )
    deliver(settings, factory, accepted["run_id"])
    result = client.get(accepted["status_url"] + "/report")
    assert result.status_code == 200, (result.text, state(client, accepted["run_id"]))
    report = result.json()["data"]
    assert [item["job_id"] for item in report["sources"]] == [job["id"]]
    assert any("模型响应超时" in note for note in report["limitations"])
    assert any("1 次限定范围补查" in note for note in report["limitations"])
    assert report["model_id"] is None


@pytest.mark.parametrize("mode", ["model", "timeout", "bad_citation", "old_consent"])
def test_synthesis_requires_new_consent_and_falls_back_safely(workflow, monkeypatch, mode):
    import json

    from app.agent_engine.research_plan import ResearchPlan
    from app.api.research_contracts import DecisionNote, ResearchNarrative

    settings, factory, client, headers, _, _, _ = workflow
    job = create_job(client, headers, "综合分析测试")
    called = []

    async def output(self, claim, task, call, **kwargs):
        called.append(task)
        if kwargs["output"] is ResearchPlan:
            return local_plan(False)
        assert task == "synthesis" and kwargs["timeout_seconds"] == 45
        data = json.loads(kwargs["context"])
        assert "matches" not in data and "profile" not in data
        if mode == "timeout":
            raise ModelFailure("MODEL_TIMEOUT")
        evidence = UUID(data["jobs"][0]["evidence"][0]["id"])
        return ResearchNarrative(
            answer=DecisionNote(
                text="该样本强调Python服务建设，可优先准备服务接口的工程证据。",
                evidence_ids=[uuid4() if mode == "bad_citation" else evidence],
            )
        )

    monkeypatch.setattr(ModelGateway, "structured_output", output)
    accepted = client.post(
        RUNS,
        headers=headers,
        json={
            "question": "这些岗位的实际工作与准备重点是什么？",
            "job_ids": [job["id"]],
            "allow_external_model": True,
            "allow_model_synthesis": mode != "old_consent",
        },
    ).json()["data"]
    if mode == "old_consent":
        with factory.begin() as db:
            db.get(ResearchRun, UUID(accepted["run_id"])).graph_version = "career-research-v1"
    configured = settings.model_copy(
        update={"llm_api_base_url": "http://127.0.0.1:1/v1", "llm_model_id": "fixture"}
    )
    deliver(configured, factory, accepted["run_id"])
    result = client.get(accepted["status_url"] + "/report")
    assert result.status_code == 200, (result.text, state(client, accepted["run_id"]))
    report = result.json()["data"]
    decision = report["decision"]
    assert decision["actions"] and decision["profile_used"] is False
    expected = "local" if mode == "old_consent" else "model" if mode == "model" else "fallback"
    assert decision["synthesis_mode"] == expected
    assert bool(decision["narrative"]) == (mode == "model")
    assert ("synthesis" in called) == (mode != "old_consent")


@pytest.mark.parametrize("budget", [False, True])
def test_missing_evidence_and_tool_budget_have_explicit_terminal_states(workflow, budget):
    settings, factory, client, headers, _, _, _ = workflow
    company = uuid4().hex
    if budget:
        create_job(client, headers, company)
        settings = settings.model_copy(update={"research_max_tool_calls": 1})
    result = client.post(
        RUNS,
        headers=headers,
        json={"question": "请列出这家公司的岗位条件。", "companies": [company]},
    )
    run_id = result.json()["data"]["run_id"]
    deliver(settings, factory, run_id)
    terminal = state(client, run_id)
    assert terminal["status"] == ("budget_exceeded" if budget else "failed"), terminal
    assert terminal["error_code"] == (
        "RESEARCH_TOOL_BUDGET_EXCEEDED" if budget else "RESEARCH_NO_EVIDENCE"
    )
    assert client.get(f"{RUNS}/{run_id}/report").status_code == 404
    assert len(client.get(f"{RUNS}/{run_id}/sources").json()["data"]["items"]) == int(budget)
    with factory() as db:
        assert not db.scalar(select(ResearchReport.id).where(ResearchReport.run_id == UUID(run_id)))


def test_recover_research_after_durable_discovery_without_repeating_tools(workflow, monkeypatch):
    settings, factory, client, headers, _, _, _ = workflow
    sample = create_job(client, headers, "恢复测试企业")
    response = client.post(
        RUNS,
        headers=headers,
        json={"question": "分析这个岗位的任职条件。", "job_ids": [sample["id"]]},
    )
    identifier = response.json()["data"]["run_id"]
    original = ResearchFlow.observe

    async def scenario():
        await checkpoints.initialize(settings)
        reached = asyncio.Event()
        ctx = {"settings": settings, "factory": factory, "worker_id": "research-recovery-test"}

        async def interrupt(_flow, _state):
            reached.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(ResearchFlow, "observe", interrupt)
        pending = asyncio.create_task(run_delivery(ctx, identifier, 1))
        try:
            await asyncio.wait_for(reached.wait(), timeout=8)
        finally:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        with factory.begin() as db:
            run = db.get(ResearchRun, UUID(identifier))
            assert run.tool_calls == 2
            run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        monkeypatch.setattr(ResearchFlow, "observe", original)
        with factory() as db:
            research.recover(db, settings)
        await run_delivery(ctx, identifier, 2)

    run_async(scenario())
    assert state(client, identifier)["status"] == "succeeded"
    with factory() as db:
        assert db.get(ResearchRun, UUID(identifier)).tool_calls == 2
    types = payloads(client.get(f"{RUNS}/{identifier}/events"))
    assert sum(event["type"] == "run_succeeded" for event in types) == 1
    assert (
        sum(
            event["task_id"] == "discovery_0" and event["type"] == "task_completed"
            for event in types
        )
        == 1
    )
