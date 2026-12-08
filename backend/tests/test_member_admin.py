from uuid import uuid4

from sqlalchemy import select
from test_research_runtime import PASSWORD, runtime  # noqa: F401
from test_username_registration import grant, invited  # noqa: F401

from app.api.job_contracts import ImportJob
from app.db.accounts import User
from app.db.admin import AdminAudit
from app.db.jobs import Job, JobSnapshot
from app.services.accounts import passwords
from app.services.jobs import import_job

API = "/api/v1"


def promote(runtime):  # noqa: F811
    _, factory, admin, headers, member, member_headers, owner = runtime
    with factory.begin() as db:
        db.get(User, owner).role = "admin"
    return factory, admin, headers, member, member_headers, owner


def test_members_can_read_shared_official_jobs_but_not_personal_imports(runtime, monkeypatch):  # noqa: F811
    factory, admin, ah, member, mh, _ = promote(runtime)
    member_email = member.get(API + "/me").json()["data"]["email"]
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    data = {
        "text": "岗位名称：共享后端工程师\n岗位职责\n维护 Python 服务\n"
        "任职要求\n熟悉 Python、数据库"
    }
    shared = admin.post(API + "/job-imports", headers=ah, json=data).json()["data"]
    personal = admin.post(
        API + "/job-imports", headers=ah, json={"text": data["text"] + "，个人调研草稿"}
    ).json()["data"]
    with factory.begin() as db:
        db.get(Job, shared["id"]).shared_with_members = True
        db.get(Job, shared["id"]).member_shared_from_version = db.get(
            JobSnapshot, shared["current_snapshot_id"]
        ).version
    assert member.get(API + "/jobs/" + shared["id"], headers=mh).status_code == 200
    assert member.get(API + "/jobs/" + personal["id"], headers=mh).status_code == 404
    results = member.get(API + "/jobs", headers=mh, params={"view": "all"}).json()["data"]
    assert shared["id"] in {job["id"] for job in results["items"]}
    assert admin.get(API + "/jobs/" + shared["id"], headers=ah).json()["data"][
        "shared_with_members"
    ]
    saved = member.put(API + f"/saved-jobs/{shared['id']}", headers=mh)
    assert saved.status_code in {200, 201}
    created = member.post(API + "/applications", headers=mh, json={"job_id": shared["id"]})
    assert created.status_code == 201, created.text
    assert admin.get(API + "/applications/" + created.json()["data"]["id"]).status_code == 404
    member.cookies.clear()
    assert member.get(API + "/jobs/" + shared["id"]).status_code == 404
    with factory.begin() as db:
        db.get(Job, shared["id"]).is_listed = False
    login = member.post(API + "/auth/login", json={"email": member_email, "password": PASSWORD})
    assert login.status_code == 200
    assert (
        member.get(
            API + "/jobs/" + shared["id"],
            headers={
                "X-CSRF-Token": login.json()["data"]["csrf_token"],
            },
        ).status_code
        == 404
    )


def test_admin_username_uses_persisted_password_outside_dev_shortcut(runtime):  # noqa: F811
    factory, admin, _, _, _, owner = promote(runtime)
    with factory.begin() as db:
        user = db.get(User, owner)
        user.username = "admin"
        user.password_hash = passwords.hash("123456")
    assert not admin.app.state.settings.dev_admin_login
    response = admin.post(API + "/auth/login", json={"username": "admin", "password": "123456"})
    assert response.status_code == 200
    assert response.json()["data"]["role"] == "admin"


def test_shared_catalogue_never_exposes_old_private_versions_or_future_pastes(runtime, monkeypatch):  # noqa: F811
    factory, admin, ah, member, mh, owner = promote(runtime)
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    link = "https://careers.example.com/" + uuid4().hex
    original = {"source_url": link, "text": "岗位名称：后端岗位\n任职要求\n私人面试批注 Python"}
    first = admin.post(API + "/job-imports", headers=ah, json=original).json()["data"]
    updated = admin.post(
        API + "/job-imports",
        headers=ah,
        json={
            **original,
            "text": "岗位名称：后端岗位\n岗位职责\n研发服务\n任职要求\n官方要求 Python",
        },
    ).json()["data"]
    with factory.begin() as db:
        job = db.get(Job, first["id"])
        job.shared_with_members = True
        job.member_shared_from_version = db.get(JobSnapshot, updated["current_snapshot_id"]).version
    path = API + "/jobs/" + first["id"]
    assert (
        member.get(path + "/snapshots/" + first["current_snapshot_id"], headers=mh).status_code
        == 404
    )
    history = member.get(path + "/history", headers=mh).json()["data"]
    assert {row["id"] for row in history["versions"]} == {updated["current_snapshot_id"]}
    private_again = admin.post(API + "/job-imports", headers=ah, json=original).json()["data"]
    assert private_again["id"] != first["id"]
    visible = member.get(path, headers=mh).json()["data"]
    assert "私人面试批注" not in visible["description"]
    with factory() as db:
        official = import_job(
            db, runtime[0], owner, ImportJob.model_validate(original), official=True
        )
        assert official.id != private_again["id"] and str(official.id) != first["id"]


def test_admin_cannot_remove_only_usable_login_identity(runtime):  # noqa: F811
    factory, admin, ah, _, _, owner = promote(runtime)
    with factory.begin() as db:
        user = db.get(User, owner)
        user.username = "pending_" + uuid4().hex[:12]
        user.email_verified_at = None
    item = next(
        user
        for user in admin.get(API + "/admin/users").json()["data"]["items"]
        if user["id"] == str(owner)
    )
    body = {
        "expected_updated_at": item["updated_at"],
        "username": None,
        "reason": "验证登录身份保护",
    }
    response = admin.patch(API + "/admin/users/" + str(owner), headers=ah, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "LOGIN_IDENTITY_REQUIRED"
    assert admin.get(API + "/me").status_code == 200


def test_admin_user_edits_revoke_sessions_and_audit_without_secrets(runtime):  # noqa: F811
    factory, admin, ah, member, _, _ = promote(runtime)
    user_id = member.get(API + "/me").json()["data"]["id"]
    users = admin.get(API + "/admin/users").json()["data"]
    item = next(user for user in users["items"] if user["id"] == user_id)
    assert "password_hash" not in str(users)
    username = "edited_" + uuid4().hex[:16]
    body = {
        "expected_updated_at": item["updated_at"],
        "username": username,
        "password": "new123",
        "role": "admin",
        "reason": "账户管理验收",
    }
    updated = admin.patch(API + "/admin/users/" + user_id, headers=ah, json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["username"] == username
    assert member.get(API + "/me").status_code == 401
    relogin = member.post(
        API + "/auth/login", json={"username": username.upper(), "password": "new123"}
    )
    assert relogin.status_code == 200
    assert relogin.json()["data"]["role"] == "admin"
    assert admin.patch(API + "/admin/users/" + user_id, headers=ah, json=body).status_code == 409
    current = next(
        user
        for user in admin.get(API + "/admin/users").json()["data"]["items"]
        if user["id"] == user_id
    )
    disabled = admin.patch(
        API + "/admin/users/" + user_id,
        headers=ah,
        json={
            "expected_updated_at": current["updated_at"],
            "status": "disabled",
            "role": "user",
            "reason": "停用测试账号",
        },
    )
    assert disabled.status_code == 200
    assert member.get(API + "/me").status_code == 401
    assert (
        member.post(
            API + "/auth/login", json={"username": username, "password": "new123"}
        ).status_code
        == 401
    )
    with factory() as db:
        events = list(db.scalars(select(AdminAudit).where(AdminAudit.target_id == user_id)))
        assert len(events) >= 2
        assert all(
            "new123" not in str(row.after_summary) and "password_hash" not in str(row.after_summary)
            for row in events
        )


def test_user_management_rejects_non_admin_csrf_and_self_lockout(runtime):  # noqa: F811
    _, admin, ah, member, mh, owner = promote(runtime)
    assert member.get(API + "/admin/users").status_code == 403
    target = str(owner)
    assert member.patch(
        API + "/admin/users/" + target, headers=mh, json={"reason": "越权验证"}
    ).status_code in {403, 422}
    users = admin.get(API + "/admin/users").json()["data"]
    item = next(user for user in users["items"] if user["id"] == target)
    body = {"expected_updated_at": item["updated_at"], "role": "user", "reason": "防止误操作"}
    assert admin.patch(API + "/admin/users/" + target, json=body).status_code == 403
    assert (
        admin.patch(
            API + "/admin/users/" + target,
            headers={**ah, "Origin": "https://evil.example"},
            json=body,
        ).status_code
        == 403
    )
    assert admin.patch(API + "/admin/users/" + target, headers=ah, json=body).status_code == 409


def test_invited_registration_accepts_six_character_password(invited):  # noqa: F811
    client, _ = invited
    token = grant(client)
    body = {"username": "six_" + uuid4().hex[:16], "password": "12345", "registration_token": token}
    assert client.post(API + "/auth/register", json=body).status_code == 422
    body["password"] = "123456"
    assert client.post(API + "/auth/register", json=body).status_code == 201
    assert (
        client.post(
            API + "/auth/login", json={"username": body["username"], "password": "123456"}
        ).status_code
        == 200
    )
