import os
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from test_accounts import signup

from app.core.config import Settings
from app.domain.accounts import AccountError
from app.domain.matching import required_qualifications
from app.domain.resume import parse_resume
from app.main import create_app

CV = """学校：原学校
学历：本科
专业：软件工程
毕业年份：2027
技术栈：Python、Redis
项目经历：
课程平台：使用 Python 实现课程服务
"""
JD = """岗位名称：后端研发实习生
工作地点：上海
岗位职责：维护服务端系统。
任职要求：
- 本科及以上学历。
- 面向 2027 届毕业生。
- 熟悉 Python、Redis、PostgreSQL。
"""


def test_resume_contract_is_mounted():
    schema = create_app(Settings(_env_file=None)).openapi()["paths"]
    assert "/api/v1/resumes" in schema
    assert "/api/v1/jobs/{job_id}/match" in schema


def sample_pdf() -> bytes:
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=400, height=400)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 10 Tf 10 350 Td (School: Example University) Tj "
        b"0 -16 Td (Skills: Python, Redis) Tj ET"
    )
    page.replace_contents(stream)
    result = BytesIO()
    pdf.write(result)
    return result.getvalue()


def test_parse_education_row_without_copying_private_contacts():
    resume = parse_resume("教育经历\n示例大学｜软件工程｜硕士｜预计2028年毕业\n手机：15500000000")
    assert (resume.school, resume.major, resume.education_level, resume.graduation_year) == (
        "示例大学",
        "软件工程",
        "master",
        2028,
    )
    assert "15500000000" not in resume.model_dump_json()


def test_degree_preference_is_not_a_hard_gate_and_multiple_cohorts_work():
    found = required_qualifications(
        ["本科及以上学历，硕士优先。", "2026—2027届均可。", "实习经验优先"]
    )
    assert [(item.field, item.target) for item in found] == [
        ("education_level", 2),
        ("graduation_year", frozenset({2026, 2027})),
    ]
    assert not required_qualifications(["2028届优先", "有本科背景者优先", "学历不限"])


@pytest.fixture
def api(monkeypatch):
    url = os.environ.get("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("A disposable migrated PostgreSQL database is required")
    objects = {}
    mail = []
    monkeypatch.setattr("app.integrations.mail.send_mail", lambda *args: mail.append(args))
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *_: None)
    monkeypatch.setattr(
        "app.integrations.resume_files.ResumeFiles.put",
        lambda _, key, data, mime: objects.__setitem__(key, data),
    )
    monkeypatch.setattr(
        "app.integrations.resume_files.ResumeFiles.get", lambda _, key: objects[key]
    )
    monkeypatch.setattr(
        "app.integrations.resume_files.ResumeFiles.delete", lambda _, key: objects.pop(key, None)
    )
    app = create_app(
        Settings(_env_file=None, app_env="test", database_url=url, smtp_host="localhost")
    )

    def sign_in(client):
        email = uuid4().hex + "@example.com"
        password = "stage-four-test-password"
        token = signup(client, mail, email)
        assert (
            client.post(
                "/api/v1/auth/email/verify", json={"token": token, "password": password}
            ).status_code
            == 200
        )
        session = client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        ).json()["data"]
        return {"X-CSRF-Token": session["csrf_token"]}

    with TestClient(app) as first, TestClient(app) as second:
        yield first, sign_in(first), second, sign_in(second), objects


def test_resume_review_isolation_match_and_erasure(api):
    client, headers, other, other_headers, stored = api
    base = "/api/v1"
    provider = "https://careers.example.com/jobs/" + uuid4().hex
    jobs = client.post(
        base + "/job-imports", headers=headers, json={"text": JD, "source_url": provider}
    ).json()["data"]
    match_path = base + "/jobs/" + jobs["id"] + "/match"
    start = client.post(match_path, headers=headers).json()["data"]
    assert start["eligibility"] == "unknown"
    assert other.post(match_path, headers=other_headers).status_code == 404

    result = client.post(base + "/resumes", headers=headers, json={"text": CV})
    assert result.status_code == 201, result.json()
    draft = result.json()["data"]
    assert draft["preview"]["school"] == "原学校"
    assert draft["preview"]["skills"] == ["Python", "Redis"]
    source = base + "/resumes/" + draft["id"]
    assert client.get(base + "/profile", headers=headers).json()["data"]["school"] is None
    assert other.get(source, headers=other_headers).status_code == 404
    assert other.get(source + "/file", headers=other_headers).status_code == 404
    assert other.delete(source, headers=other_headers).status_code == 404
    assert client.get(source + "/file", headers=headers).content.decode() == CV.strip()

    edited = {
        **draft["preview"],
        "school": "修正后的学校",
        "graduation_year": 2026,
        "skills": [*draft["preview"]["skills"], "TypeScript"],
    }
    assert (
        client.post(
            source + "/confirm", headers=headers, json={"profile_version": 9, "preview": edited}
        ).status_code
        == 409
    )
    confirmed = client.post(
        source + "/confirm", headers=headers, json={"profile_version": 1, "preview": edited}
    )
    assert confirmed.status_code == 200, confirmed.json()
    profile = client.get(base + "/profile", headers=headers).json()["data"]
    assert profile["school"] == "修正后的学校"
    mismatch = client.post(match_path, headers=headers).json()["data"]
    assert mismatch["eligibility"] == "ineligible"
    assert mismatch["profile_version"] == 2
    assert "PostgreSQL" in mismatch["skill_gaps"]
    assert any(item["source"] == "resume_supported" for item in mismatch["skills"])

    change = client.patch(
        base + "/profile", headers=headers, json={"profile_version": 2, "graduation_year": 2027}
    )
    assert change.status_code == 200
    current = client.post(match_path, headers=headers).json()["data"]
    assert current["eligibility"] == "eligible"
    update = client.post(
        base + "/job-imports",
        headers=headers,
        json={
            "source_url": provider,
            "text": JD.replace("本科", "硕士"),
        },
    ).json()["data"]
    assert update["id"] == jobs["id"] and update["current_snapshot_id"] != current["snapshot_id"]
    newer = client.post(match_path, headers=headers).json()["data"]
    assert (
        newer["eligibility"] == "ineligible"
        and newer["snapshot_id"] == update["current_snapshot_id"]
    )
    history = client.get(match_path, headers=headers).json()["data"]["items"]
    assert {item["profile_version"] for item in history} == {1, 2, 3}

    assert client.delete(source, headers=headers).status_code == 200
    assert client.get(source + "/file", headers=headers).status_code == 404
    assert stored == {}
    personal_skills = client.get(base + "/profile/skills", headers=headers).json()["data"]["items"]
    assert [(row["skill_name"], row["evidence_type"]) for row in personal_skills] == [
        ("TypeScript", "self_reported")
    ]
    assert client.get(match_path, headers=headers).json()["data"]["items"] == []
    result = client.get(base + "/profile", headers=headers).json()["data"]
    assert result["school"] is None and result["graduation_year"] == 2027


def test_pdf_limits_and_retryable_deletion(api, monkeypatch):
    client, headers, _, _, stored = api
    path = "/api/v1/resumes/pdf"
    assert client.post(path, headers=headers, content=b"not PDF").status_code == 415
    pdf_headers = {**headers, "Content-Type": "application/pdf"}
    assert client.post(path, headers=pdf_headers, content=b"not PDF").status_code == 422
    assert (
        client.post(path, headers=pdf_headers, content=b"x" * (4 * 1024 * 1024 + 1)).status_code
        == 413
    )
    result = client.post(
        path, headers={**pdf_headers, "X-File-Name": "fixture.pdf"}, content=sample_pdf()
    )
    assert result.status_code == 201, result.json()
    draft = result.json()["data"]
    assert draft["preview"]["school"] == "Example University"
    assert draft["preview"]["skills"] == ["Python", "Redis"]
    assert draft["file_name"] == "fixture.pdf"
    source = "/api/v1/resumes/" + draft["id"]
    assert client.get(source + "/file", headers=headers).headers["cache-control"] == "no-store"

    def storage_offline(*_):
        raise AccountError(503, "STORAGE_OFFLINE", "Unavailable")

    monkeypatch.setattr("app.integrations.resume_files.ResumeFiles.delete", storage_offline)
    assert client.delete(source, headers=headers).status_code == 503
    assert client.get(source, headers=headers).status_code == 404
    assert client.get(source + "/file", headers=headers).status_code == 404
    assert (
        client.get("/api/v1/resumes", headers=headers).json()["data"]["items"][0]["parse_status"]
        == "deleting"
    )
    monkeypatch.setattr(
        "app.integrations.resume_files.ResumeFiles.delete", lambda _, key: stored.pop(key, None)
    )
    assert client.delete(source, headers=headers).status_code == 200
    assert stored == {}


def test_personalized_full_page_ranking_and_self_report(api):
    client, headers, other, other_headers, _ = api
    base = "/api/v1"
    company = "匹配验收-" + uuid4().hex
    first = client.post(
        base + "/job-imports",
        headers=headers,
        json={"text": JD + "\n招聘方向：维护后端项目。", "company_name": company},
    ).json()["data"]
    client.post(
        base + "/job-imports",
        headers=headers,
        json={
            "text": JD.replace("Python、Redis、PostgreSQL", "Java 和 Linux"),
            "company_name": company,
        },
    )
    profile = client.patch(
        base + "/profile",
        headers=headers,
        json={
            "profile_version": 1,
            "education_level": "bachelor",
            "graduation_year": 2027,
            "experiences": [
                {
                    "kind": "project",
                    "organization": "订单平台",
                    "contribution": "用 Redis 缓存订单，使用 PostgreSQL 持久化交易。",
                    "responsibility": "未使用过 Python。",
                }
            ],
        },
    ).json()["data"]
    skill = client.post(base + "/profile/skills", headers=headers, json={"name": "java"}).json()[
        "data"
    ]
    assert skill["skill_name"] == "Java" and skill["evidence_type"] == "self_reported"
    match_path = base + "/jobs/" + first["id"] + "/match"
    analysis = client.post(match_path, headers=headers).json()["data"]
    redis = next(item for item in analysis["skills"] if item["name"] == "Redis")
    assert redis["experience_evidence"]["organization"] == "订单平台"
    assert "Redis" in redis["experience_evidence"]["excerpt"]
    assert "Redis" not in analysis["skill_gaps"]
    assert "Python" in analysis["skill_gaps"]
    assert (
        other.delete(base + "/profile/skills/" + skill["id"], headers=other_headers).status_code
        == 404
    )
    query = base + "/jobs?view=recommended&scope=all&page_size=1&sort=match"
    criteria = {"company": company}
    page = client.get(query, headers=headers, params=criteria).json()["data"]
    assert (
        page["personalized"] is True
        and page["total"] == 2
        and page["items"][0]["id"] == first["id"]
    )
    assert other.get(query, headers=other_headers, params=criteria).json()["data"]["items"] == []
    assert (
        client.patch(
            base + "/profile",
            headers=headers,
            json={
                "profile_version": profile["profile_version"] + 1,
                "personalized_matching": False,
                "skills_in_matching": False,
            },
        ).status_code
        == 200
    )
    assert (
        client.get(query, headers=headers, params=criteria).json()["data"]["personalized"] is False
    )
    assert client.post(match_path, headers=headers).json()["data"]["skills"] == []
