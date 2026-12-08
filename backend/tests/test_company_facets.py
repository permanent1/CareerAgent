from uuid import UUID

from test_jobs import JD, jobs  # noqa: F401

from app.db.jobs import Job

API = "/api/v1"


def test_company_facets_only_include_visible_listed_campus_jobs_and_ignore_search_filters(jobs):  # noqa: F811
    first, a, second, b, _ = jobs
    ids = []
    for name, category, listed in [
        ("有校招公司", "campus", True),
        ("无校招公司", None, True),
        ("已移除公司", "campus", False),
    ]:
        result = first.post(
            API + "/job-imports",
            headers=a,
            json={"text": JD + "\n" + name, "company_name": name},
        )
        job_id = UUID(result.json()["data"]["id"])
        ids.append(job_id)
        with first.app.state.session_factory.begin() as db:
            job = db.get(Job, job_id)
            job.employment_type, job.is_listed = category, listed
    hidden = second.post(
        API + "/job-imports",
        headers=b,
        json={"text": JD + "\n其他用户", "company_name": "他人私有公司"},
    ).json()["data"]
    with first.app.state.session_factory.begin() as db:
        db.get(Job, UUID(hidden["id"])).employment_type = "campus"

    def facets(client, headers, **params):
        response = client.get(API + "/jobs", headers=headers, params=params)
        assert response.status_code == 200
        return response.json()["data"]["company_facets"]

    expected = [{"name": "有校招公司", "count": 1}]
    assert facets(first, a) == expected
    assert facets(first, a, q="搜不到", company="不存在", city="深圳") == expected
    assert facets(first, {}) == []
    assert facets(second, b) == [{"name": "他人私有公司", "count": 1}]
    with first.app.state.session_factory.begin() as db:
        shared = db.get(Job, ids[0])
        shared.shared_with_members, shared.member_shared_from_version = True, 1
    assert expected[0] in facets(second, b)
    with first.app.state.session_factory.begin() as db:
        db.get(Job, ids[0]).is_listed = False
    assert expected[0] not in facets(second, b)
