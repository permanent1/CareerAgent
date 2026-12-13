import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.api.research_contracts import ResearchRequest
from app.core.config import Settings
from app.domain.research import ModelFailure
from app.integrations.llm_gateway import ModelGateway


def configured():
    return Settings(_env_file=None, app_env="test").model_copy(
        update={
            "llm_api_base_url": "https://provider.example/v1",
            "llm_model_id": "fixture",
        }
    )


def test_native_calls_share_accounting_and_drop_reasoning(monkeypatch):
    from app.integrations.llm_gateway import model_budget

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    keys, charges, bodies = [], [], []

    def reserve(_db, _settings, _claim, _task, key, *_args):
        if key in keys:
            raise ModelFailure("MODEL_CALL_ALREADY_RECORDED")
        keys.append(key)
        return uuid4()

    monkeypatch.setattr(model_budget, "reserve", reserve)
    monkeypatch.setattr(model_budget, "settle", lambda *args: charges.append(args[3:5]))

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 12, "completion_tokens": 9},
                "choices": [
                    {
                        "message": {
                            "reasoning_content": "PRIVATE",
                            "content": "PRIVATE",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_task",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ],
            },
        )

    async def run():
        claim = SimpleNamespace(run_id=uuid4(), deadline=datetime.now(UTC) + timedelta(minutes=1))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = ModelGateway(configured(), Session, http)
            kwargs = dict(
                messages=[{"role": "user", "content": "岗位"}],
                tools=[{"type": "function", "function": {"name": "finish_task"}}],
            )
            result = await gateway.tool_turn(claim, "tm_1_analysis_0", "decide", **kwargs)
            assert result.calls[0].arguments == {} and result.calls[0].name == "finish_task"
            assert "PRIVATE" not in result.model_dump_json()
            with pytest.raises(ModelFailure, match="MODEL_CALL_ALREADY_RECORDED"):
                await gateway.tool_turn(claim, "tm_1_analysis_0", "decide", **kwargs)

    asyncio.run(run())
    assert len(bodies) == 1 and bodies[0]["tool_choice"] == "required"
    assert charges == [("completed", (12, 9))]


@pytest.mark.parametrize(
    ("external", "agents", "model", "expected"),
    [
        (True, False, True, False),
        (False, True, True, False),
        (True, True, False, False),
        (True, True, True, True),
    ],
)
def test_agent_mode_requires_independent_consent_and_model(external, agents, model, expected):
    from app.agent_engine.research_team import team_enabled

    q = ResearchRequest(question="研究岗位证据").model_copy(
        update={
            "allow_external_model": external,
            "allow_agent_reasoning": agents,
        }
    )
    s = configured() if model else Settings(_env_file=None, app_env="test")
    assert team_enabled(q, s) is expected


def test_specialists_exchange_grounded_messages_and_replay_completed_calls():
    from app.agent_engine.research_team import ResearchTeam
    from app.agent_engine.research_tools import MatchOutput, PinnedJobs
    from app.api.research_contracts import ResearchEvidence, SnapshotRef
    from app.integrations.llm_gateway import ModelToolCall, ToolTurn
    from app.services.research_materials import EvidenceAnalysis, SearchScope

    scope = SearchScope(companies=[], keywords=["Python"])
    ref = SnapshotRef(job_id=uuid4(), snapshot_id=uuid4())
    evidence = ResearchEvidence(
        **ref.model_dump(), id=uuid4(), field="skills", excerpt="熟悉 Python"
    )
    journal, calls, tools_used = {}, [], []

    class Flow:
        settings = configured()
        request = ResearchRequest(
            question="研究岗位证据",
            allow_agent_reasoning=True,
            allow_external_model=True,
            include_profile=True,
        )
        claim = object()

        async def db(self, func, *args):
            assert func.__name__ == "reserve_tool"

        async def journal(self, key, stage, schema, action, start, summary):
            if key not in journal:
                journal[key] = (await action()).model_dump(mode="json")
            return schema.model_validate(journal[key])

        async def domain_result(self, role, index, scope):
            tools_used.append(role)
            if role == "discovery":
                return PinnedJobs(refs=[ref])
            if role == "analysis":
                return EvidenceAnalysis(evidence=[evidence], findings=[], skills=[])
            if role == "matching":
                return MatchOutput(profile_version=859874, matches=[])
            raise AssertionError(role)

        async def check_team_sources(self, refs):
            return

        async def observe(self, state):
            tools_used.append("observer")
            return {"followup": False, "round": 0}

        async def structured_output(self, claim, task_id, call_id, *, context, output, **kwargs):
            ctx = json.loads(context)
            completed = set(ctx["completed"])
            if "discovery" not in completed:
                roles = ["discovery"]
            elif "analysis" not in completed:
                roles = ["analysis", "matching"]
            else:
                assert any(
                    m["recipient"] == "observer" and m["summary"] == "请核对 Python"
                    for m in ctx["messages"]
                )
                roles = ["observer"]
            calls.append(task_id)
            return output.model_validate(
                {"assignments": [{"role": role, "goal": "核验岗位材料"} for role in roles]}
            )

        async def tool_turn(self, claim, task_id, call_id, *, messages, tools, **kwargs):
            calls.append(task_id)
            encoded = json.dumps(messages, ensure_ascii=False)
            assert "859874" not in encoded
            role = next(
                r for r in ("discovery", "matching", "analysis", "observer") if r in task_id
            )
            available = {t["function"]["name"] for t in tools}
            assert "web_search" not in available
            if role == "observer":
                assert "请核对 Python" in encoded
            results = [m for m in messages if m["role"] == "tool"]
            if not results:
                name = {
                    "discovery": "job_search",
                    "analysis": "job_evidence_stats",
                    "matching": "match_jobs",
                    "observer": "verify_sources",
                }[role]
                args = {}
            elif role == "analysis" and len(results) == 1:
                assert str(evidence.id) in results[0]["content"]
                name, args = (
                    "send_message",
                    {
                        "recipient": "observer",
                        "summary": "请核对 Python",
                        "evidence_ids": [str(evidence.id)],
                    },
                )
            elif role == "observer" and len(results) == 1:
                name, args = (
                    "send_message",
                    {
                        "recipient": "supervisor",
                        "summary": "JD 提及 Python。",
                        "evidence_ids": [str(evidence.id)],
                    },
                )
            else:
                name, args = "finish_task", {}
            assert name in available
            return ToolTurn(
                calls=[ModelToolCall(id="c" + str(len(results)), name=name, arguments=args)]
            )

    flow = Flow()
    flow.gateway = flow
    result = asyncio.run(ResearchTeam(flow, scope).run())
    assert result.collaboration.mode == "autonomous"
    assert result.collaboration.rounds == 3 and len(result.collaboration.messages) >= 2
    assert set(tools_used) == {"discovery", "matching", "analysis", "observer"}
    counts = (len(calls), len(tools_used))
    replay = asyncio.run(ResearchTeam(flow, scope).run())
    assert replay == result and counts == (len(calls), len(tools_used))


@pytest.mark.parametrize(
    ("code", "fatal"),
    [
        ("MODEL_CALL_ALREADY_RECORDED", False),
        ("MODEL_BUDGET_EXCEEDED", True),
        ("RESEARCH_TOOL_BUDGET_EXCEEDED", True),
    ],
)
def test_unknown_response_degrades_and_budget_errors_propagate(code, fatal):
    from app.agent_engine.research_team import ResearchTeam
    from app.services.research_materials import SearchScope

    class Flow:
        settings = configured()
        request = ResearchRequest(
            question="研究岗位证据", allow_agent_reasoning=True, allow_external_model=True
        )
        claim = object()

        async def journal(self, key, stage, schema, action, start, summary):
            return await action()

        async def structured_output(self, *args, **kwargs):
            raise ModelFailure(code)

        async def check_team_sources(self, refs):
            return

    flow = Flow()
    flow.gateway = flow
    work = ResearchTeam(flow, SearchScope(companies=[], keywords=[None])).run()
    if fatal:
        with pytest.raises(ModelFailure, match=code):
            asyncio.run(work)
    else:
        result = asyncio.run(work)
        assert result.collaboration.mode == "fallback"
        assert "无法恢复" in "".join(result.collaboration.limitations)


@pytest.mark.parametrize("case", ["private_query", "unseen_url", "mcp_unavailable", "success"])
def test_web_tools_use_only_scoped_public_inputs_and_recover_from_mcp_errors(monkeypatch, case):
    import sys

    from app.agent_engine.research_team import ResearchTeam
    from app.domain.research import ResearchFailure
    from app.services.research_materials import SearchScope

    calls = []
    source = {
        "id": "web-good",
        "url": "https://example.org/job",
        "title": "招聘说明",
        "excerpt": "技术说明",
        "fetched_at": datetime.now(UTC),
        "content_hash": "b" * 64,
    }

    async def lookup(settings, name, args):
        calls.append((name, args))
        if case == "mcp_unavailable":
            raise ResearchFailure("MCP_WEB_UNAVAILABLE")
        return {"sources": [source]}

    monkeypatch.setitem(
        sys.modules, "app.integrations.mcp_web", SimpleNamespace(call_web_tool=lookup)
    )
    request = ResearchRequest(
        question="联系我 private@example.org。Python 岗位有哪些要求？",
        allow_external_model=True,
        allow_agent_reasoning=True,
        allow_web_access=True,
    )
    flow = SimpleNamespace(
        request=request,
        settings=configured().model_copy(update={"mcp_web_url": "http://loopback.test"}),
    )
    team = ResearchTeam(
        flow, SearchScope(companies=["private@example.org"], keywords=["private@example.org"])
    )
    public = team.public_queries()
    assert public and "private" not in str(public)
    if case == "private_query":
        with pytest.raises(ModelFailure, match="TEAM_QUERY_DENIED"):
            asyncio.run(team.external("web_search", {"query": request.question}, set()))
        assert not calls
    elif case == "unseen_url":
        with pytest.raises(ModelFailure, match="TEAM_URL_DENIED"):
            asyncio.run(team.external("web_fetch", {"url": "https://example.org/private"}, set()))
        assert not calls
    else:
        result = asyncio.run(team.external("web_search", {"query": public[0]}, set()))
        assert len(calls) == 1
        if case == "mcp_unavailable":
            assert result.limitation and not result.sources
        else:
            assert result.sources[0].id == source["id"]


@pytest.mark.parametrize("case", ["profile", "unknown_tool", "arguments", "citation", "early_stop"])
def test_untrusted_delegations_and_tool_calls_cannot_expand_scope(case):
    from pydantic import ValidationError

    from app.agent_engine.research_team import ResearchTeam
    from app.integrations.llm_gateway import ModelToolCall
    from app.services.research_materials import SearchScope

    calls = []

    class Flow:
        settings = configured()
        request = ResearchRequest(
            question="研究岗位证据", allow_external_model=True, allow_agent_reasoning=True
        )
        claim = object()

        async def journal(self, key, stage, schema, action, start, summary):
            return await action()

        async def check_team_sources(self, refs):
            return

        async def structured_output(self, *args, output, **kwargs):
            calls.append("supervisor")
            return output(
                assignments=[{"role": "matching", "goal": "匹配档案"}] if case == "profile" else []
            )

        async def db(self, *args):
            return

    flow = Flow()
    flow.gateway = flow
    team = ResearchTeam(flow, SearchScope(companies=[], keywords=[None]))
    if case in ("profile", "early_stop"):
        result = asyncio.run(team.run())
        assert calls == ["supervisor"] and result.collaboration.mode == "fallback"
        return
    name, args = {
        "unknown_tool": ("match_jobs", {}),
        "arguments": ("job_search", {"owner": "alien"}),
        "citation": (
            "send_message",
            {"recipient": "supervisor", "summary": "事实", "evidence_ids": ["made-up"]},
        ),
    }[case]
    call = ModelToolCall(id="call_x", name=name, arguments=args)
    with pytest.raises((ModelFailure, ValidationError)):
        asyncio.run(team.dispatch("discovery", call, ["job_search", "send_message"], set(), set()))


def test_discovery_followup_selects_authorized_keyword_and_invalidates_old_analysis():
    from app.agent_engine.research_team import ResearchTeam
    from app.agent_engine.research_tools import PinnedJobs
    from app.api.research_contracts import SnapshotRef
    from app.integrations.llm_gateway import ModelToolCall
    from app.services.research_materials import EvidenceAnalysis, SearchScope

    indexes = []
    first = SnapshotRef(job_id=uuid4(), snapshot_id=uuid4())
    second = SnapshotRef(job_id=uuid4(), snapshot_id=uuid4())

    class Flow:
        settings = configured()
        request = ResearchRequest(question="比较后端与服务端岗位")

        async def domain_result(self, role, index, scope):
            indexes.append((role, index, scope.companies))
            if role == "discovery":
                return PinnedJobs(refs=[first if index == 0 else second])
            return EvidenceAnalysis(evidence=[], findings=[], skills=[])

    team = ResearchTeam(Flow(), SearchScope(companies=["腾讯"], keywords=["后端", "服务端"]))
    team.completed = {"discovery", "analysis", "observer"}
    team.evidence = {"old-evidence": "旧样本"}
    call = ModelToolCall(id="next", name="job_search", arguments={"keyword_index": 1})
    receipt = asyncio.run(team.dispatch("discovery", call, ["job_search"], set(), set()))
    team.absorb("discovery", [receipt])
    assert team.refs == [second]
    assert team.completed == {"discovery"}
    assert team.evidence == {}
    asyncio.run(team.domain("analysis"))
    assert indexes == [("discovery", 1, ["腾讯"]), ("analysis", 1, ["腾讯"])]
    invalid = ModelToolCall(id="bad", name="job_search", arguments={"keyword_index": 2})
    with pytest.raises(ModelFailure, match="TEAM_QUERY_DENIED"):
        asyncio.run(team.dispatch("discovery", invalid, ["job_search"], set(), set()))


def test_previous_sample_message_cannot_finalize_new_sample():
    from app.agent_engine.research_team import Delegation, ResearchTeam, ToolReceipt
    from app.api.research_contracts import AgentMessage
    from app.services.research_materials import SearchScope

    flow = SimpleNamespace(
        request=ResearchRequest(question="重新核对岗位证据"),
        settings=configured().model_copy(update={"research_team_max_rounds": 1}),
    )
    team = ResearchTeam(flow, SearchScope(companies=[], keywords=[None]))
    team.completed = {"discovery", "analysis"}
    team.evidence = {"current": "新样本"}
    team.collaboration.messages = [
        AgentMessage(
            sender="observer",
            recipient="supervisor",
            summary="旧样本结论",
            evidence_ids=["old"],
        )
    ]

    async def delegate(_round):
        return Delegation(assignments=[{"role": "observer", "goal": "检查新样本"}])

    async def specialist(_round, _assignment):
        return [ToolReceipt(observation={"verified": True}, completed=True)]

    team.delegate, team.specialist = delegate, specialist
    assert asyncio.run(team.run()).collaboration.mode == "fallback"
