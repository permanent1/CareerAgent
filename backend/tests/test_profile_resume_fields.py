import asyncio
import json
from uuid import UUID

import pytest
from pydantic import ValidationError
from test_resume_matching import api as api

from app.api.account_contracts import ProfileFields
from app.api.resume_contracts import ResumePreview
from app.core.config import Settings
from app.domain.resume import parse_resume


def test_profile_supports_contacts_sections_and_multiple_recruitment_types():
    profile = ProfileFields.model_validate(
        {
            "phone": "13800000000",
            "contact_email": "cv@example.com",
            "github_url": "https://github.com/example/project",
            "gitee_url": "https://gitee.com/example",
            "current_location": "杭州",
            "education_background": "示例大学 计算机科学 本科",
            "professional_skills": "Python、Redis",
            "academic_achievements": "论文一篇",
            "awards": "一等奖",
            "self_evaluation": "善于协作",
            "target_recruitment_types": ["internship", "campus"],
        }
    )
    assert profile.target_recruitment_types == ["internship", "campus"]
    assert ResumePreview.model_validate({"phone": profile.phone}).phone == "13800000000"
    with pytest.raises(ValidationError):
        ProfileFields.model_validate({"github_url": "javascript:alert(1)"})
    with pytest.raises(ValidationError):
        ProfileFields.model_validate({"gitee_url": "https://evil.example/gitee.com"})


def test_local_contact_extraction_and_complete_sections():
    from app.domain.resume_profile import parse_profile, redact_resume

    source = """姓名：张示例
电话：13800000000
邮箱：cv@example.com
现居住地：杭州
GitHub：https://github.com/example/project
Gitee：https://gitee.com/example
教育背景
示例大学 计算机科学 本科
专业技能
熟悉 Python、Redis
学术成果
论文一篇
获奖荣誉
一等奖
个人评价
善于协作
"""
    result = parse_profile(source, parse_resume(source))
    assert result.display_name == "张示例"
    assert result.phone == "13800000000"
    assert result.contact_email == "cv@example.com"
    assert result.current_location == "杭州"
    assert result.github_url == "https://github.com/example/project"
    assert result.education_background == "示例大学 计算机科学 本科"
    assert result.professional_skills == "熟悉 Python、Redis"
    assert result.academic_achievements == "论文一篇"
    assert result.awards == "一等奖"
    assert result.self_evaluation == "善于协作"
    redacted = redact_resume(source, result)
    for private in ["张示例", "13800000000", "cv@example.com", "https://github.com", "杭州"]:
        assert private not in redacted
    assert "示例大学" in redacted


def test_deepseek_body_uses_json_object_with_explicit_schema():
    from app.integrations.llm_gateway import structured_body

    settings = Settings(
        _env_file=None,
        llm_api_base_url="https://api.deepseek.com",
        llm_model_id="deepseek-flash",
        llm_input_usd_per_million="2",
        llm_output_usd_per_million="8",
    )
    body = json.loads(structured_body(settings, "提取", "数据", ResumePreview, 1500))
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 1500
    assert body["thinking"] == {"type": "disabled"}
    assert "JSON" in body["messages"][0]["content"]
    assert "school" in body["messages"][0]["content"]


def test_ai_output_rejects_invented_resume_content():
    from app.domain.resume_profile import ResumeEnrichment, validate_enrichment

    source = "专业技能：熟悉 Python\n项目经历：课程平台"
    with pytest.raises(ValueError):
        validate_enrichment(ResumeEnrichment(academic_achievements="发表顶会论文"), source)
    validate_enrichment(ResumeEnrichment(professional_skills="熟悉 Python"), source)


@pytest.mark.parametrize(
    "private_heading", ["基本信息", "个人基本信息", "个人资料概况", "补充说明", "政治面貌"]
)
def test_redaction_collects_only_allowed_sections_and_preserves_school_name(private_heading):
    from app.domain.resume_profile import parse_profile, redact_resume

    source = f"现居住地：杭州\n教育背景\n杭州大学 计算机\n{private_heading}\n张三\n专业技能\nPython"
    context = redact_resume(source, parse_profile(source, parse_resume(source)))
    assert "张三" not in context
    assert "杭州大学" in context
    assert "Python" in context


@pytest.mark.parametrize(
    "fields",
    [
        {"education_level": "doctorate"},
        {"graduation_year": 2027},
        {"work_experience_months": 720},
        {"experiences": [{"kind": "project", "organization": "Python", "start_month": "2027-01"}]},
        {"education_background": "[已隐藏]大学"},
    ],
)
def test_model_cannot_invent_qualifications_dates_or_redaction_placeholders(fields):
    from app.domain.resume_profile import ResumeEnrichment, validate_enrichment

    with pytest.raises(ValueError):
        validate_enrichment(
            ResumeEnrichment.model_validate(fields), "专业技能\nPython\n[已隐藏]大学"
        )


def test_ai_resume_consent_isolation_preview_and_erasure(api):
    from app.domain.resume_profile import ResumeEnrichment
    from app.services import research, resume_ai

    client, headers, other, other_headers, _ = api
    settings = client.app.state.settings
    settings.llm_api_base_url = "https://api.deepseek.com"
    settings.llm_model_id = "deepseek-flash"
    text = (
        "姓名：张示例\n电话：13800000000\n教育背景\n示例大学\n"
        "专业技能\n熟悉 Python\n获奖荣誉\n一等奖"
    )
    row = client.post("/api/v1/resumes", headers=headers, json={"text": text}).json()["data"]
    path = "/api/v1/resumes/" + row["id"]
    body = {"allow_external_model": True}
    assert client.post(path + "/parse", headers=headers, json=body).status_code == 403
    assert other.post(path + "/parse", headers=other_headers, json=body).status_code == 404
    saved = client.patch(
        "/api/v1/profile",
        headers=headers,
        json={
            "profile_version": 1,
            "allow_external_resume_processing": True,
            "target_recruitment_types": ["internship", "campus"],
        },
    )
    assert saved.status_code == 200, saved.json()
    run = client.post(path + "/parse", headers=headers, json=body)
    assert run.status_code == 202, run.json()
    run_id = run.json()["data"]["run_id"]
    assert (
        client.post(path + "/parse", headers=headers, json=body).json()["data"]["run_id"] == run_id
    )
    assert (
        client.post(
            path + "/confirm",
            headers=headers,
            json={"profile_version": 2, "preview": row["preview"]},
        ).status_code
        == 409
    )
    factory = client.app.state.session_factory
    with factory() as db:
        claim = research.claim_run(db, settings, UUID(run_id), 1, "resume-test")

    async def database(action, *args, **kwargs):
        with factory() as db:
            return action(db, *args, **kwargs)

    class Gateway:
        async def structured_output(self, *args, **kwargs):
            assert "张示例" not in kwargs["context"]
            assert "13800000000" not in kwargs["context"]
            return ResumeEnrichment(
                awards="一等奖", professional_skills="熟悉 Python", major="虚构的专业"
            )

    asyncio.run(resume_ai.execute(settings, claim, database, Gateway()))
    with factory() as db:
        research.finish_claim(db, claim, "succeeded")
    preview = client.get(path, headers=headers).json()["data"]["preview"]
    detail = client.get(path, headers=headers).json()["data"]
    assert detail["discarded_fields"] == ["major"]
    assert preview["major"] is None
    assert preview["phone"] == "13800000000"
    assert client.get("/api/v1/profile", headers=headers).json()["data"]["phone"] is None
    result = client.post(
        path + "/confirm", headers=headers, json={"profile_version": 2, "preview": preview}
    )
    assert result.status_code == 200, result.json()
    profile = client.get("/api/v1/profile", headers=headers).json()["data"]
    assert profile["awards"] == "一等奖"
    assert profile["phone"] == "13800000000"
    assert profile["target_recruitment_types"] == ["internship", "campus"]
    assert client.delete(path, headers=headers).status_code == 200
    profile = client.get("/api/v1/profile", headers=headers).json()["data"]
    assert profile["phone"] is None and profile["awards"] is None


def test_worker_rechecks_withdrawn_consent(api):
    from app.services import research, resume_ai

    client, headers, _, _, _ = api
    settings = client.app.state.settings
    settings.llm_api_base_url = "https://api.deepseek.com"
    settings.llm_model_id = "deepseek-flash"
    row = client.post(
        "/api/v1/resumes", headers=headers, json={"text": "教育背景\n示例大学\n专业技能\nPython"}
    ).json()["data"]
    path = "/api/v1/resumes/" + row["id"]
    client.patch(
        "/api/v1/profile",
        headers=headers,
        json={"profile_version": 1, "allow_external_resume_processing": True},
    )
    run_id = client.post(
        path + "/parse", headers=headers, json={"allow_external_model": True}
    ).json()["data"]["run_id"]
    client.patch(
        "/api/v1/profile",
        headers=headers,
        json={"profile_version": 2, "allow_external_resume_processing": False},
    )
    factory = client.app.state.session_factory
    with factory() as db:
        claim = research.claim_run(db, settings, UUID(run_id), 1, "withdrawn-test")
    with factory() as db, pytest.raises(Exception) as error:
        resume_ai.source(db, settings, claim)
    assert getattr(error.value, "code", "") == "RESUME_AI_CONSENT_REQUIRED"


def test_reupload_refreshes_a_failed_draft_without_duplicating_file(api):
    from test_resume_layout import CV

    from app.db.resumes import Resume
    from app.services import research

    client, headers, _, _, objects = api
    settings = client.app.state.settings
    settings.llm_api_base_url = "https://api.deepseek.com"
    settings.llm_model_id = "deepseek-flash"
    client.patch(
        "/api/v1/profile",
        headers=headers,
        json={"profile_version": 1, "allow_external_resume_processing": True},
    )
    row = client.post("/api/v1/resumes", headers=headers, json={"text": CV}).json()["data"]
    path = "/api/v1/resumes/" + row["id"]
    run_id = client.post(
        path + "/parse", headers=headers, json={"allow_external_model": True}
    ).json()["data"]["run_id"]
    factory = client.app.state.session_factory
    with factory() as db:
        claim = research.claim_run(db, settings, UUID(run_id), 1, "failed-upload-test")
    with factory() as db:
        research.finish_claim(db, claim, "failed", "MODEL_INVALID_OUTPUT")
    with factory() as db, db.begin():
        old = db.get(Resume, UUID(row["id"]))
        old.parsed_content = {"school": None, "experiences": []}
    refreshed = client.post("/api/v1/resumes", headers=headers, json={"text": CV}).json()["data"]
    assert refreshed["id"] == row["id"]
    assert refreshed["preview"]["school"] == "示例大学"
    assert len(refreshed["preview"]["experiences"]) == 4
    assert len(objects) == 1
