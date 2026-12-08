"""Synthetic fixtures matching common multi-education, dated PDF resume layouts."""

import os
from pathlib import Path

import pytest

from app.domain.resume import parse_resume
from app.domain.resume_profile import parse_profile, redact_resume

CV = """张示例
求职意向：后端实习 | 2028 届
电话：13800000000 | 邮箱：cv@example.com | 现居：湖南省长沙市（可异地）
教育背景
示例大学（双一流） 计算机学院 · 电子信息（硕士） 2025.09 - 2028.06（预计）
示例大学 计算机学院 · 软件工程（本科） 2021.09 - 2025.06
荣誉与外语：研究生国家奖学金；英语 CET-6。
专业技能
● 后端开发：熟悉 Python（FastAPI）与 Redis。
实习经历
示例创新中心 算法与工程开发实习生 2024.08 - 2024.11
● 数据流水线：构建 Python 清洗服务，优化批量
请求超时问题。
项目经历
求职平台 —— 岗位匹配 核心开发 2026.08 - 2026.12
技术栈：Python、FastAPI、Redis
● 异步任务：实现任务恢复。
● 检索：实现证据溯源。
社区质量测试平台（开源项目） 核心开发 2026.10 - 2026.12
技术栈：TypeScript、PostgreSQL
● 自动化：构建浏览器测试。
临床报告系统（已上线） 项目负责人 2025.02 - 2026.05
● 服务：实现接口联调。
学术成果与竞赛荣誉
● 第一作者：示例会议论文。
● 竞赛荣誉：程序设计三等奖。
"""


def test_dated_layout_local_preview_has_highest_education_and_real_experiences():
    result = parse_profile(CV, parse_resume(CV))
    assert result.school == "示例大学"
    assert result.education_level == "master"
    assert result.major == "电子信息"
    assert result.graduation_year == 2028
    assert result.display_name == "张示例"
    assert result.phone == "13800000000"
    assert result.current_location == "湖南省长沙市（可异地）"
    assert len(result.experiences) == 4
    assert [row.kind for row in result.experiences] == [
        "internship",
        "project",
        "project",
        "project",
    ]
    internship = result.experiences[0]
    assert internship.organization == "示例创新中心"
    assert internship.start_month == "2024-08"
    assert internship.end_month == "2024-11"
    assert "请求超时问题" in internship.contribution
    assert "示例会议" in result.academic_achievements
    assert "三等奖" in result.awards
    assert "论文" not in result.experiences[-1].contribution


def test_dates_remain_intact_while_phone_email_and_profile_header_are_private():
    result = parse_profile(CV, parse_resume(CV))
    context = redact_resume(CV, result)
    for date in ["2025.09 - 2028.06", "2024.08 - 2024.11", "2026.10 - 2026.12"]:
        assert date in context
    for private in ["张示例", "13800000000", "cv@example.com", "湖南省长沙市（可异地）"]:
        assert private not in context
    assert "学术成果与竞赛荣誉" in context


def test_valid_model_fields_survive_one_unsupported_field():
    from app.domain.resume_profile import ResumeEnrichment, grounded_enrichment

    value = ResumeEnrichment(
        school="示例大学",
        major="不存在的专业",
        experiences=[
            {"kind": "project", "organization": "求职平台", "contribution": "实现任务恢复。"}
        ],
        education_level="master",
        graduation_year=2028,
    )
    safe, discarded = grounded_enrichment(value, CV)
    assert safe.school == "示例大学"
    assert safe.major is None
    assert len(safe.experiences) == 1
    assert discarded == ["major"]


def test_only_supported_skills_and_experiences_are_kept():
    from app.domain.resume_profile import ResumeEnrichment, grounded_enrichment

    value = ResumeEnrichment(
        skills=["Python", "编造技能"],
        experiences=[
            {
                "kind": "project",
                "organization": "求职平台",
                "start_month": "2099-01",
                "contribution": "编造的成果",
            },
            {"kind": "internship", "organization": "虚构公司"},
        ],
    )
    safe, discarded = grounded_enrichment(value, CV)
    assert safe.skills == ["Python"]
    assert safe.experiences[0].start_month is None
    assert safe.experiences[0].contribution is None
    assert len(safe.experiences) == 1
    assert set(discarded) == {"skills", "experiences"}


def test_model_pdf_format_normalization_is_bounded_and_does_not_relax_user_dto():
    from pydantic import ValidationError

    from app.api.resume_contracts import ResumePreview
    from app.domain.resume_profile import ResumeEnrichment

    result = ResumeEnrichment.model_validate_json(
        """{"school":"示例大学","major":"",
      "skills":null,"experiences":[{"kind":"project","organization":"平台",
      "start_month":"2026.8","end_month":"2026/12"}]}""",
        strict=True,
    )
    assert result.major is None
    assert result.skills == []
    assert result.experiences[0].start_month == "2026-08"
    with pytest.raises(ValidationError):
        ResumePreview.model_validate(
            {"experiences": [{"kind": "project", "organization": "平台", "start_month": "2026.8"}]}
        )


def test_supplied_pdf_layout_opt_in():
    from app.integrations.resume_pdf import extract_pdf

    path = os.getenv("CAREERAGENT_TEST_RESUME_PATH")
    if not path:
        pytest.skip("Optional private resume fixture supplied via environment")
    source = extract_pdf(Path(path).read_bytes())
    result = parse_profile(source, parse_resume(source))
    assert result.school and result.major and result.education_level
    assert result.graduation_year
    assert len(result.experiences) == 4
    assert sum(row.kind == "internship" for row in result.experiences) == 1
    assert sum(row.kind == "project" for row in result.experiences) == 3
    assert all(row.start_month and row.end_month for row in result.experiences)
    context = redact_resume(source, result)
    assert result.display_name not in context
    assert result.phone not in context
    assert result.contact_email not in context
    assert "[电话已隐藏]" not in context
