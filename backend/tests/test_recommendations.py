import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from test_job_retrieval import seed_job, seed_snapshot, seed_source

from app.api.account_contracts import ProfileDocument
from app.api.job_contracts import JobQuery
from app.core.config import Settings
from app.db.accounts import Profile, User
from app.db.job_actions import Application, SavedJob
from app.db.jobs import JobEvidence
from app.services.jobs import find_jobs
from app.services.recommendations import recommendation_score


def job(**changes):
    data = dict(
        company_name="示例公司",
        source_url="https://careers.example.com/job/1",
        source_kind="source_page",
        skills=["Python", "Redis"],
        salary_min=200,
        salary_max=300,
        salary_currency="CNY",
        salary_period="day",
        last_verified_at=datetime.now(UTC),
    )
    return SimpleNamespace(**{**data, **changes})


def test_unknown_dimensions_are_excluded_and_explained():
    result = recommendation_score(job(salary_min=None, salary_max=None), "open_confirmed", None, [])
    assert result.dimensions[1].score is None
    assert result.dimensions[2].score is None
    assert result.available_weight == 40
    assert result.score is not None
    assert "评级" in result.dimensions[0].explanation


def test_salary_comparison_requires_same_currency_period_and_enough_visible_peers():
    result = recommendation_score(job(), "open_confirmed", {"python"}, [100, 200, 250, 300, 400])
    assert result.dimensions[1].score == 50
    assert result.dimensions[2].score == 50
    insufficient = recommendation_score(job(), "open_confirmed", set(), [100, 200])
    assert insufficient.dimensions[1].score is None
    assert insufficient.dimensions[2].score == 0


def test_no_personal_signal_without_authorized_matching_and_no_future_freshness_boost():
    result = recommendation_score(job(), "stale", None, [])
    assert result.dimensions[2].score is None
    assert result.dimensions[3].score < 100


def test_profile_collaborative_consent_defaults_to_false_and_can_be_changed():
    assert ProfileDocument(profile_version=1).model_dump()["collaborative_recommendations"] is False
    body = ProfileDocument.model_validate(
        {"profile_version": 1, "collaborative_recommendations": True}
    )
    assert body.model_dump(exclude_unset=True)["collaborative_recommendations"] is True


@pytest.fixture
def recommendations_db():
    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a migrated disposable PostgreSQL database")
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            yield db
    finally:
        engine.dispose()


def _user(db, *, consent=True, personalized=True, status="active", deleted_at=None):
    user = User(
        email=f"{uuid4().hex}@example.com",
        password_hash="test-only",
        status=status,
        deleted_at=deleted_at,
    )
    db.add(user)
    db.flush()
    profile = Profile(user_id=user.id, personalized_matching=personalized)
    profile.collaborative_recommendations = consent
    db.add(profile)
    db.flush()
    return user, profile


def _job(db, source, company, now, **fields):
    row = seed_job(
        db,
        "开发工程师",
        source_id=source,
        **(
            {
                "company_name": company,
                "first_seen_at": now - timedelta(days=30),
                "last_verified_at": now,
                "verification_status": "open_confirmed",
            }
            | fields
        ),
    )
    seed_snapshot(db, row)
    return row


def test_itemcf_uses_distinct_authorized_peers_and_weighted_cosine(recommendations_db):
    from app.repositories.collaborative import itemcf_scores

    db = recommendations_db
    now = datetime.now(UTC)
    company = uuid4().hex
    owner, profile = _user(db)
    source = seed_source(db)
    seed = _job(db, source, company, now)
    target = _job(db, source, company, now)
    private = _job(db, None, company, now, owner_id=owner.id)
    unlisted = _job(db, source, company, now, is_listed=False)
    db.add(SavedJob(user_id=owner.id, job_id=seed.id, created_at=now))
    peers = [_user(db) for _ in range(3)]
    for index, (peer, _) in enumerate(peers):
        db.add_all(
            [
                SavedJob(user_id=peer.id, job_id=seed.id, created_at=now),
                SavedJob(user_id=peer.id, job_id=target.id, created_at=now),
                SavedJob(user_id=peer.id, job_id=private.id, created_at=now),
                SavedJob(user_id=peer.id, job_id=unlisted.id, created_at=now),
                Application(
                    user_id=peer.id,
                    job_id=target.id,
                    stage="submitted",
                    created_at=now,
                    updated_at=now,
                )
                if index == 0
                else Application(
                    user_id=peer.id,
                    job_id=target.id,
                    stage="preparing",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
    only_target, _ = _user(db)
    db.add(SavedJob(user_id=only_target.id, job_id=target.id, created_at=now))
    db.flush()

    # Seed (1,1,1,0), target (3,2,2,1), cosine 7/sqrt(54).
    def scores():
        return dict(db.execute(itemcf_scores(owner.id, now).select()).tuples().all())

    assert scores() == {target.id: pytest.approx(0.9525793444)}
    for record, field, value in (
        (peers[0][1], "collaborative_recommendations", False),
        (peers[0][1], "personalized_matching", False),
        (peers[0][0], "status", "disabled"),
        (peers[0][0], "deleted_at", now),
        (profile, "collaborative_recommendations", False),
    ):
        previous = getattr(record, field)
        setattr(record, field, value)
        db.flush()
        assert not scores()
        setattr(record, field, previous)
        db.flush()


def test_recommendations_rank_before_pagination_and_respect_explicit_date(recommendations_db):
    db = recommendations_db
    now = datetime.now(UTC)
    company = uuid4().hex
    owner, profile = _user(db)
    profile.education_level = "bachelor"
    profile.preferred_locations = ["上海"]
    source = seed_source(db)
    seed = _job(db, source, uuid4().hex, now)
    candidate = _job(db, source, company, now, posted_at=now - timedelta(days=3))
    conflict = _job(db, source, company, now, posted_at=now, degree_requirement="master")
    lower_a = _job(
        db, source, company, now, location_text="深圳", posted_at=now - timedelta(days=2)
    )
    lower_b = _job(
        db, source, company, now, location_text="深圳", posted_at=now - timedelta(days=1)
    )
    _job(db, source, company, now, is_listed=False)
    _job(db, source, company, now, verification_status="closed_confirmed")
    db.add(
        JobEvidence(
            job_id=conflict.id,
            snapshot_id=conflict.current_snapshot_id,
            field_name="degree_requirement",
            source_excerpt="硕士及以上学历",
            extraction_method="rule",
        )
    )
    db.add(SavedJob(user_id=owner.id, job_id=seed.id, created_at=now))
    for _ in range(3):
        peer, _ = _user(db)
        for row in (seed, candidate, conflict):
            db.add(SavedJob(user_id=peer.id, job_id=row.id, created_at=now))
    db.flush()
    settings = Settings(_env_file=None, app_env="test")

    def page(number, sort="relevance"):
        result = find_jobs(
            db,
            settings,
            owner.id,
            JobQuery(
                company=company,
                page=number,
                page_size=1,
                sort=sort,
            ),
        )
        assert result.total == 4
        return result.items[0]

    ranked = [page(index) for index in range(1, 5)]
    assert [row.id for row in ranked] == [
        candidate.id,
        *sorted([lower_a.id, lower_b.id]),
        conflict.id,
    ]
    assert ranked[0].recommendation.mode == "hybrid"
    assert ranked[0].recommendation.score == 100
    assert ranked[0].recommendation.collaborative_available is True
    assert ranked[1].recommendation.score == pytest.approx(14.3)
    assert ranked[1].recommendation.collaborative_available is False
    assert page(1, sort="posted").id == conflict.id
    assert page(1, sort="match").id == candidate.id
    assert page(1, sort="verified").id == min(row.id for row in ranked)
    assert all(isinstance(row.id, UUID) for row in ranked)


def test_offline_metrics_report_unavailable_without_evaluable_history():
    from app.domain.collaborative import evaluate_rankings

    assert evaluate_rankings([], 2) is None
    report = evaluate_rankings([(["y", "x"], {"x", "z"}), (["x"], {"x"})], 2)
    assert report.recall_at_k == 0.75
    assert report.ndcg_at_k == pytest.approx(0.6934264036)


def test_temporal_evaluation_does_not_learn_held_out_interactions(recommendations_db):
    from app.evaluate_recommendations import evaluate

    db = recommendations_db
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=2)
    source = seed_source(db)
    first = _job(db, source, uuid4().hex, now)
    second = _job(db, source, uuid4().hex, now)
    owner, _ = _user(db)
    db.add(SavedJob(user_id=owner.id, job_id=first.id, created_at=cutoff - timedelta(days=1)))
    db.add(SavedJob(user_id=owner.id, job_id=second.id, created_at=cutoff + timedelta(days=1)))
    peers = [_user(db)[0] for _ in range(3)]
    for peer in peers:
        db.add(SavedJob(user_id=peer.id, job_id=first.id, created_at=cutoff - timedelta(days=1)))
        db.add(SavedJob(user_id=peer.id, job_id=second.id, created_at=cutoff - timedelta(days=1)))
    db.flush()
    metrics = evaluate(db, cutoff, now, k=1, max_users=100)
    assert metrics["status"] == "evaluated"
    assert metrics["evaluated_users"] == 1
    assert metrics["recall_at_k"] == 1.0
    assert metrics["ndcg_at_k"] == 1.0
    for peer in peers:
        db.query(SavedJob).filter(SavedJob.user_id == peer.id, SavedJob.job_id == second.id).update(
            {SavedJob.created_at: cutoff + timedelta(hours=1)}
        )
    db.flush()
    metrics = evaluate(db, cutoff, now, k=1, max_users=100)
    assert metrics["recall_at_k"] == 0.0
    assert metrics["ndcg_at_k"] == 0.0


def test_unknown_job_location_is_excluded_from_content_score_and_detail_agrees(recommendations_db):
    from app.db.jobs import JobSnapshot
    from app.services.jobs import job_detail

    db = recommendations_db
    now = datetime.now(UTC)
    owner, profile = _user(db, consent=False)
    profile.preferred_locations = ["上海"]
    source = seed_source(db)
    company = uuid4().hex
    candidate = _job(db, source, company, now, location_text=None)
    db.get(JobSnapshot, candidate.current_snapshot_id).extracted_fields = {
        "description": "岗位原文",
        "responsibilities": [],
        "requirements": [],
    }
    db.flush()
    result = find_jobs(
        db, Settings(_env_file=None, app_env="test"), owner.id, JobQuery(company=company)
    )
    recommendation = result.items[0].recommendation
    assert recommendation.mode == "quality"
    assert recommendation.score == 100.0
    assert recommendation.available_weight == 10
    detail = job_detail(db, candidate.id, owner.id)
    assert detail.recommendation == recommendation
