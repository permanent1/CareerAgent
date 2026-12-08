import json
import os
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.accounts import User
from app.db.jobs import Job, JobEmbedding, JobSnapshot, JobSource
from app.embed_jobs import index_public_job
from app.integrations import job_embeddings
from app.repositories.job_retrieval import ranked_jobs

AT = datetime(2026, 11, 25, tzinfo=UTC)


def provider_settings(**overrides):
    return Settings(
        _env_file=None,
        **(
            {
                "job_embedding_url": "https://embeddings.example.com/v1/embeddings",
                "job_embedding_model": "test-embedding-v1",
                "job_embedding_dimension": 3,
                "job_embedding_api_key": "test-model-key",
            }
            | overrides
        ),
    )


def install_transport(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(job_embeddings.httpx, "Client", partial(httpx.Client, transport=transport))


def test_embedding_queries_require_explicit_operator_opt_in():
    settings = provider_settings()
    assert job_embeddings.embedding_provider(settings, search=True) is None
    assert job_embeddings.embedding_provider(settings) is not None


def test_embedding_adapter_sends_model_and_minimum_input(monkeypatch):
    def respond(request):
        assert request.url == "https://embeddings.example.com/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer test-model-key"
        assert json.loads(request.content) == {"model": "test-embedding-v1", "input": "后端开发"}
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0, 3.0, 4.0]}]})

    install_transport(monkeypatch, respond)
    provider = job_embeddings.embedding_provider(
        provider_settings(job_embedding_search_enabled=True), search=True
    )
    assert provider is not None
    assert provider.embed("后端开发") == [0.0, 0.6, 0.8]


@pytest.mark.parametrize("vector", [[1, 2], [0, 0, 0], [True, 0, 1], [1, 3.5e38, 2]])
def test_embedding_adapter_rejects_invalid_cosine_vectors(monkeypatch, vector):
    install_transport(
        monkeypatch,
        lambda _request: httpx.Response(200, json={"data": [{"index": 0, "embedding": vector}]}),
    )
    provider = job_embeddings.embedding_provider(provider_settings())
    assert provider is not None
    with pytest.raises(job_embeddings.EmbeddingUnavailable):
        provider.embed("Python")


def test_embedding_adapter_does_not_follow_redirects(monkeypatch):
    def respond(request):
        assert request.url.host == "embeddings.example.com"
        return httpx.Response(307, headers={"Location": "https://redirect.example.com/"})

    install_transport(monkeypatch, respond)
    provider = job_embeddings.embedding_provider(provider_settings())
    assert provider is not None
    with pytest.raises(job_embeddings.EmbeddingUnavailable):
        provider.embed("Python")


@pytest.fixture
def retrieval_db():
    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a migrated disposable PostgreSQL database")
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            yield db
    finally:
        engine.dispose()


def seed_source(db, *, embedding_allowed=True, market="CN"):
    source = JobSource(
        slug=uuid4().hex,
        name="Test source",
        base_url="https://jobs.example.com/",
        source_type="fixture",
        license_status="approved",
        enabled=True,
        market=market,
        access_policy={"embedding_allowed": embedding_allowed},
    )
    db.add(source)
    db.flush()
    return source.id


def seed_job(db, title, *, source_id=None, owner_id=None, **details):
    job = Job(
        title=title,
        visibility="private" if owner_id is not None else "public",
        source_id=source_id,
        source_job_id=uuid4().hex if source_id else None,
        owner_user_id=owner_id,
        **(
            {
                "first_seen_at": AT,
                "location_text": "上海",
                "country_code": "CN" if source_id else None,
            }
            | details
        ),
    )
    db.add(job)
    db.flush()
    return job


def seed_snapshot(db, job, *, version=1, make_current=True):
    snapshot = JobSnapshot(
        job_id=job.id,
        version=version,
        object_key=f"safe-test-object/{uuid4().hex}",
        original_mime_type="text/plain",
        content_hash="a" * 64,
        fetched_at=AT,
    )
    db.add(snapshot)
    db.flush()
    if make_current:
        job.current_snapshot_id = snapshot.id
        db.flush()
    return snapshot.id


class TestEmbeddingProvider:
    __test__ = False
    model = "test-embedding-v1"
    dimension = 3

    def __init__(self, result=None):
        self.result = result
        self.received = []

    def embed(self, content):
        self.received.append(content)
        if isinstance(self.result, Exception):
            raise self.result
        assert self.result is not None
        return self.result


def seed_vector(db, job_id, snapshot_id, vector, *, model="test-embedding-v1"):
    db.add(
        JobEmbedding(
            job_id=job_id,
            snapshot_id=snapshot_id,
            embedding_model=model,
            dimension=len(vector),
            embedding=vector,
            chunk_index=0,
            text_hash="a" * 64,
        )
    )
    db.flush()


def test_keywords_match_chinese_substrings_and_escape_sql_wildcards(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    exact = seed_job(db, "后端开发", source_id=source, description_summary="维护 Python%_服务")
    seed_job(db, "后端工程师", source_id=source, description_summary="维护 PythonXX服务")
    seed_job(db, "前端开发", source_id=source, description_summary="维护 Python%_服务")
    jobs, total, status = ranked_jobs(
        db,
        select(Job).where(Job.source_id == source),
        "后端，Ｐｙｔｈｏｎ％＿",
        sort="relevance",
        page=1,
        page_size=10,
        embedder=None,
    )
    assert ([job.id for job in jobs], total, status) == ([exact.id], 1, "keyword_only")


def test_job_date_sort_keeps_total_and_stable_page_order(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    oldest = seed_job(db, "后端", source_id=source, last_verified_at=AT)
    newest = seed_job(db, "后端", source_id=source, last_verified_at=AT + timedelta(days=1))
    same_date = seed_job(db, "后端", source_id=source, last_verified_at=AT + timedelta(days=1))
    unknown = seed_job(db, "后端", source_id=source)
    candidates = select(Job).where(Job.source_id == source)
    pages = [
        ranked_jobs(db, candidates, "后端", sort="verified", page=n, page_size=1, embedder=None)
        for n in range(1, 6)
    ]
    assert [page[0][0].id for page in pages[:4]] == [
        *sorted([newest.id, same_date.id]),
        oldest.id,
        unknown.id,
    ]
    assert all(total == 4 for _, total, _ in pages)
    assert pages[4][0] == []


def test_published_date_sort_without_keyword_does_not_request_embeddings(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    posted = seed_job(db, "后端", source_id=source, posted_at=AT)
    newer_verified = seed_job(db, "前端", source_id=source, last_verified_at=AT + timedelta(days=1))
    provider = TestEmbeddingProvider()
    jobs, total, status = ranked_jobs(
        db,
        select(Job).where(Job.source_id == source),
        " ",
        sort="posted",
        page=1,
        page_size=10,
        embedder=provider,
    )
    assert ([job.id for job in jobs], total, status) == (
        [posted.id, newer_verified.id],
        2,
        "not_requested",
    )
    assert provider.received == []


def test_unindexed_candidates_are_searched_locally_without_requesting_embeddings(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    job = seed_job(db, "后端开发", source_id=source)
    provider = TestEmbeddingProvider()
    jobs, total, status = ranked_jobs(
        db,
        select(Job).where(Job.id == job.id),
        "后端",
        sort="relevance",
        page=1,
        page_size=10,
        embedder=provider,
    )
    assert ([result.id for result in jobs], total, status) == ([job.id], 1, "keyword_only")
    assert provider.received == []


def test_hybrid_respects_current_snapshot_model_dimension_and_public_scope(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    restricted_source = seed_source(db, embedding_allowed=False)
    query = "后端"
    best = seed_job(db, "后端工程师", source_id=source)
    synonym = seed_job(db, "服务端开发", source_id=source)
    distant = seed_job(db, "办公助理", source_id=source)
    wrong_city = seed_job(db, "平台工程师", source_id=source, location_text="北京")
    old_version = seed_job(db, "旧版岗位", source_id=source)
    wrong_model = seed_job(db, "其他模型岗位", source_id=source)
    wrong_dimension = seed_job(db, "其他维度岗位", source_id=source)
    revoked = seed_job(db, "撤回许可岗位", source_id=restricted_source)
    owner = User(email=f"{uuid4().hex}@example.com", password_hash="test-only")
    db.add(owner)
    db.flush()
    private = seed_job(db, "团队内部岗位", owner_id=owner.id)
    for job in (best, synonym, wrong_city, revoked, private):
        seed_vector(db, job.id, seed_snapshot(db, job), [1, 0, 0])
    seed_vector(db, distant.id, seed_snapshot(db, distant), [0, 1, 0])
    seed_vector(db, wrong_dimension.id, seed_snapshot(db, wrong_dimension), [1, 0])
    seed_vector(db, wrong_model.id, seed_snapshot(db, wrong_model), [1, 0, 0], model="other-model")
    seed_vector(db, old_version.id, seed_snapshot(db, old_version), [1, 0, 0])
    seed_snapshot(db, old_version, version=2)

    candidates = select(Job).where(
        Job.location_text == "上海",
        Job.id.in_(
            [
                job.id
                for job in (
                    best,
                    synonym,
                    distant,
                    wrong_city,
                    old_version,
                    wrong_model,
                    wrong_dimension,
                    revoked,
                    private,
                )
            ]
        ),
    )
    embedder = TestEmbeddingProvider([1, 0, 0])
    jobs, total, status = ranked_jobs(
        db, candidates, query, sort="relevance", page=1, page_size=10, embedder=embedder
    )
    assert ([job.id for job in jobs], total, status) == ([best.id, synonym.id], 2, "active")
    assert embedder.received == [query]


@pytest.mark.parametrize("failed_layer", ["database", "provider"])
def test_semantic_failure_preserves_keyword_page(retrieval_db, failed_layer):
    db = retrieval_db
    source = seed_source(db)
    job = seed_job(db, "后端开发", source_id=source)
    if failed_layer == "database":
        db.execute(text("CREATE TEMP TABLE job_embeddings (job_id UUID) ON COMMIT DROP"))
    else:
        seed_vector(db, job.id, seed_snapshot(db, job), [1, 0, 0])
    gateway = TestEmbeddingProvider(job_embeddings.EmbeddingUnavailable())
    results, total, status = ranked_jobs(
        db,
        select(Job).where(Job.id == job.id),
        "后端",
        sort="relevance",
        page=1,
        page_size=10,
        embedder=gateway,
    )
    assert ([result.id for result in results], total, status) == ([job.id], 1, "keyword_only")
    assert gateway.received == ([] if failed_layer == "database" else ["后端"])


def test_public_index_is_idempotent_per_current_snapshot(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    job = seed_job(
        db,
        "后端开发",
        source_id=source,
        company_name="示例公司",
        description_summary="维护公开 API",
        skills=["Python", "PostgreSQL"],
        search_text="完整原文其他部分",
    )
    original = seed_snapshot(db, job)
    gateway = TestEmbeddingProvider([1, 0, 0])
    assert index_public_job(db, source, job.id, gateway)
    assert not index_public_job(db, source, job.id, gateway)
    revised = seed_snapshot(db, job, version=2)
    assert index_public_job(db, source, job.id, gateway)
    assert set(
        db.scalars(select(JobEmbedding.snapshot_id).where(JobEmbedding.job_id == job.id))
    ) == {original, revised}
    content = "后端开发\n示例公司\n维护公开 API\nPython、PostgreSQL"
    assert gateway.received == [content, content]


def test_public_index_never_sends_private_or_embedding_restricted_jobs(retrieval_db):
    db = retrieval_db
    source = seed_source(db)
    restricted_source = seed_source(db, embedding_allowed=False)
    restricted = seed_job(db, "许可仅展示", source_id=restricted_source)
    seed_snapshot(db, restricted)
    owner = User(email=f"{uuid4().hex}@example.com", password_hash="test-only")
    db.add(owner)
    db.flush()
    private = seed_job(db, "个人导入 JD", owner_id=owner.id)
    seed_snapshot(db, private)
    gateway = TestEmbeddingProvider()
    assert not index_public_job(db, restricted_source, restricted.id, gateway)
    assert not index_public_job(db, source, private.id, gateway)
    assert gateway.received == []
