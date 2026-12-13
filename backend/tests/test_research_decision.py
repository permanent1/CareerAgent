import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from app.api.research_contracts import (
    DecisionNote,
    ReportBody,
    ResearchEvidence,
    ResearchMatch,
    ResearchNarrative,
    ResearchRequest,
    ResearchSkills,
    ResearchSource,
)
from app.api.resume_contracts import ConditionCheck, SkillCheck
from app.db.accounts import Profile
from app.db.jobs import JobSnapshot
from app.domain.research import ResearchFailure
from app.services.research_decision import (
    build_decision,
    preparation_gaps,
    synthesis_context,
    validate_decision,
)


@pytest.fixture
def sample():
    job, snapshot, evidence = uuid4(), uuid4(), uuid4()
    body = ReportBody(
        requested_companies=[],
        keyword=None,
        city=None,
        scope="all",
        sample_limit=20,
        sources=[
            ResearchSource(
                job_id=job,
                snapshot_id=snapshot,
                company="样例企业",
                title="校招开发",
                location="上海",
                source_url="https://example.org/job",
                snapshot_version=1,
                captured_at=datetime.now(UTC),
                last_verified_at=datetime.now(UTC),
                verification_status="open_confirmed",
            )
        ],
        evidence=[
            ResearchEvidence(
                id=evidence,
                job_id=job,
                snapshot_id=snapshot,
                field="requirements",
                excerpt="本科及以上，熟悉 Python 和 Redis",
            )
        ],
        findings=[],
        skills=[
            ResearchSkills(skill=s, job_count=1, company_count=1, evidence_ids=[evidence])
            for s in ["Python", "Redis"]
        ],
        matches=[
            ResearchMatch(
                job_id=job,
                snapshot_id=snapshot,
                eligibility="eligible",
                conditions=[
                    ConditionCheck(
                        field="education_level",
                        label="学历",
                        status="eligible",
                        jd_excerpt="本科及以上",
                        profile_evidence="本科",
                    )
                ],
                gaps=["Redis"],
                skills=[
                    SkillCheck(name="Python", source="resume_supported", jd_excerpt="Python"),
                    SkillCheck(name="Redis", source=None, jd_excerpt="Redis"),
                ],
            )
        ],
        limitations=[],
        profile_version=1,
    )
    profile = Profile(
        user_id=uuid4(),
        profile_version=1,
        education_level="bachelor",
        graduation_year=2027,
        skills_in_matching=True,
        preferred_locations=["上海"],
        display_name="私密姓名",
        phone="13800138000",
        contact_email="private@example.org",
        experience_summary="私有简历内容",
    )
    snapshots = {
        snapshot: JobSnapshot(
            id=snapshot,
            extracted_fields={
                "degree_requirement": "bachelor",
                "graduation_year": 2027,
                "employment_type": "campus",
            },
        )
    }
    return body, profile, snapshots


def test_decision_uses_real_evidence_and_deliverables_without_inventing_salary(sample):
    body, profile, snapshots = sample
    body.decision = build_decision(
        body,
        ResearchRequest(question="我应该先投哪些校招岗位？", include_profile=True),
        snapshots,
        profile,
    )
    validate_decision(body)
    row = body.decision.jobs[0]
    assert row.recommendation == "apply_now" and row.salary is None
    assert row.missing_evidence == ["Redis"] and row.supported_skills == ["Python"]
    practice = [a for a in body.decision.actions if a.category == "practice"]
    assert len(practice) == 1 and "Redis" in practice[0].title
    assert "并发" in practice[0].deliverable and practice[0].done_when
    assert any("薪资未披露" in q for q in row.questions)


@pytest.mark.parametrize(
    "case,expected",
    [
        ("no_profile", "compare_only"),
        ("disabled", "verify_first"),
        ("unknown", "verify_first"),
        ("closed", "deprioritize"),
        ("conflict", "deprioritize"),
        ("no_proof", "prepare_first"),
    ],
)
def test_decision_does_not_promote_unknown_or_incompatible_jobs(sample, case, expected):
    body, profile, snapshots = sample
    include = case != "no_profile"
    if case == "disabled":
        profile.skills_in_matching = False
        body.matches[0].skills = []
        body.matches[0].gaps = []
    if case == "unknown":
        body.sources[0].verification_status = "unknown"
    if case == "closed":
        body.sources[0].verification_status = "closed_confirmed"
    if case == "conflict":
        body.matches[0].eligibility = "ineligible"
        body.matches[0].conditions[0].status = "ineligible"
    if case == "no_proof":
        body.matches[0].skills[0].source = None
        body.matches[0].gaps = ["Python", "Redis"]
    body.decision = build_decision(
        body,
        ResearchRequest(question="对比岗位后给出准备建议。", include_profile=include),
        snapshots,
        profile,
    )
    validate_decision(body)
    assert body.decision.jobs[0].recommendation == expected
    if not include or case == "disabled":
        assert not body.decision.jobs[0].missing_evidence
        assert all(s.missing_evidence_count is None for s in body.decision.skill_priorities)


def test_synthesis_context_omits_profile_and_rejects_unknown_citations(sample):
    body, profile, snapshots = sample
    body.decision = build_decision(
        body,
        ResearchRequest(question="比较岗位实际工作要求。", include_profile=True),
        snapshots,
        profile,
    )
    context = synthesis_context(body, "联系13800138000或private@example.org，比较这些岗位")
    assert "私密姓名" not in context and "私有简历内容" not in context
    assert "13800138000" not in context and "private@example.org" not in context
    assert "matches" not in json.loads(context)
    body.decision.narrative = ResearchNarrative(
        answer=DecisionNote(text="这个结论引用了不属于本报告的证据。", evidence_ids=[uuid4()])
    )
    with pytest.raises(ResearchFailure, match="SYNTHESIS_CITATION_INVALID"):
        validate_decision(body)
    body.decision.narrative = None
    body.decision.actions[0].job_ids = [uuid4()]
    with pytest.raises(ResearchFailure, match="DECISION_INVALID"):
        validate_decision(body)


def test_synthesis_uses_team_conclusions_only_when_their_evidence_was_sent(sample):
    from app.api.research_contracts import AgentCollaboration, AgentMessage

    body, _, _ = sample
    cite = str(body.evidence[0].id)
    body.agent_collaboration = AgentCollaboration(
        mode="autonomous",
        messages=[
            AgentMessage(
                sender="analysis",
                recipient="supervisor",
                summary="岗位提及 Python。",
                evidence_ids=[cite],
            ),
            AgentMessage(
                sender="analysis",
                recipient="supervisor",
                summary="过期样本结论",
                evidence_ids=[str(uuid4())],
            ),
        ],
    )
    context = json.loads(synthesis_context(body, "比较岗位"))
    assert context["team_findings"] == [{"summary": "岗位提及 Python。", "evidence_ids": [cite]}]


def test_preferences_require_confirmation_instead_of_promoting_a_mismatched_job(sample):
    body, profile, snapshots = sample
    profile.preferred_locations = ["北京"]
    profile.target_recruitment_types = ["internship"]
    body.decision = build_decision(
        body,
        ResearchRequest(question="这个岗位是否适合优先投递？", include_profile=True),
        snapshots,
        profile,
    )
    assert body.decision.jobs[0].recommendation == "verify_first"
    assert any("意向城市不同" in q for q in body.decision.jobs[0].questions)
    assert any("招聘类型不同" in q for q in body.decision.jobs[0].questions)


def test_legacy_report_remains_readable(sample):
    body, _, _ = sample
    legacy = body.model_dump(exclude={"decision"})
    for match in legacy["matches"]:
        match.pop("skills")
    parsed = ReportBody.model_validate(legacy)
    assert parsed.decision is None and parsed.matches[0].skills == []


def test_one_language_and_preferred_middleware_are_not_all_mandatory_gaps():
    fields = {
        "requirements": [
            "精通至少一门编程语言，包括但不仅限于：Python、Go、Java、C++（Golang技术栈优先）",
            "掌握扎实的数据结构知识，有常见的分布式中间件经验优先（Redis、MySQL、Kafka）",
        ]
    }
    gaps, notes = preparation_gaps(
        fields, ["Go", "Java", "C++", "数据结构", "MySQL", "Kafka"], ["Python", "Redis"]
    )
    assert gaps == ["数据结构"]
    assert any("已有Python证据" in n for n in notes)
    assert any("加分项" in n and "Kafka" in n for n in notes)
    gaps, _ = preparation_gaps(fields, ["Python", "Go", "Java", "C++"], [])
    assert gaps == ["Python"]  # one preparation path, never a four-language checklist
    gaps, _ = preparation_gaps(
        {"requirements": ["熟悉Java/Scala语言，包括JVM并发"]}, ["Java", "Scala"], []
    )
    assert gaps == ["Java"]


def test_internship_availability_requires_confirmation_even_with_matching_skills(sample):
    body, profile, snapshots = sample
    next(iter(snapshots.values())).extracted_fields["requirements"] = [
        "每周实习4天以上，连续实习3个月以上。"
    ]
    body.decision = build_decision(
        body,
        ResearchRequest(question="这个实习岗位可以优先投递吗？", include_profile=True),
        snapshots,
        profile,
    )
    assert body.decision.jobs[0].recommendation == "verify_first"
    assert any("每周实习4天" in q for q in body.decision.jobs[0].questions)


def test_synthesis_timeout_reaches_http_transport_without_changing_client():
    from app.core.config import Settings
    from app.integrations.llm_gateway import read_chat_response

    settings = Settings(
        _env_file=None,
        app_env="test",
        llm_api_base_url="http://127.0.0.1:1/v1",
        llm_model_id="fixture",
        llm_input_usd_per_million="1",
        llm_output_usd_per_million="2",
        llm_timeout_seconds=0.1,
    )

    async def provider(request):
        assert request.extensions["timeout"]["read"] == 45
        return httpx.Response(200, content=b"{}")

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(provider), timeout=0.1
        ) as client:
            result = await read_chat_response(settings, client, b"{}", timeout_seconds=45)
            assert result[0] == 200 and client.timeout.read == 0.1

    asyncio.run(check())
