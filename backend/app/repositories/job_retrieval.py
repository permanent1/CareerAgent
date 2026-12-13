import re
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Select, and_, case, func, literal, or_, select, union_all
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.db.jobs import Job, JobEmbedding, JobSource
from app.domain.jobs import searchable
from app.integrations.job_embeddings import EmbeddingUnavailable, JobEmbedder, validated_embedding

SemanticStatus = Literal["active", "keyword_only", "not_requested"]
TOKEN_SEPARATORS = re.compile(r"[\s,，、。;；!！?？:：()\[\]{}（）《》|]+")
COSINE_DISTANCE_LIMIT = 0.55
RRF_RANK_CONSTANT = 60


def authorized_embedding_sources() -> Select[tuple[JobSource]]:
    return select(JobSource).where(
        JobSource.enabled.is_(True),
        JobSource.license_status == "approved",
        JobSource.market == "CN",
        JobSource.access_policy.contains({"embedding_allowed": True}),
    )


def public_embedding_scope(candidates: Select[tuple[Job]]) -> Select[tuple[Job]]:
    source_authorized = (
        authorized_embedding_sources()
        .with_only_columns(JobSource.id)
        .where(JobSource.id == Job.source_id)
        .correlate(Job)
        .exists()
    )
    return candidates.where(
        Job.visibility == "public",
        Job.country_code == "CN",
        Job.owner_user_id.is_(None),
        Job.is_listed.is_(True),
        Job.moderation_hidden.is_(False),
        Job.current_snapshot_id.is_not(None),
        source_authorized,
    )


def _keyword_candidates(
    candidates: Select[tuple[Job]], query: str
) -> tuple[Select[tuple[Job]], ColumnElement[int]]:
    terms = dict.fromkeys(term for term in TOKEN_SEPARATORS.split(searchable(query)) if term)
    score = literal(0)
    if not terms:
        return candidates.where(literal(False)), score

    for term in terms:
        escaped = term.replace("/", "//").replace("%", "/%").replace("_", "/_")
        pattern = f"%{escaped}%"
        title = Job.title.ilike(pattern, escape="/")
        company = Job.company_name.ilike(pattern, escape="/")
        location = Job.location_text.ilike(pattern, escape="/")
        candidates = candidates.where(
            or_(
                title,
                company,
                location,
                Job.description_summary.ilike(pattern, escape="/"),
                Job.search_text.ilike(pattern, escape="/"),
            )
        )
        score = score + case(
            (func.lower(Job.title) == term, 12),
            (func.lower(Job.company_name) == term, 10),
            (title, 8),
            (company, 6),
            (location, 4),
            else_=1,
        )
    return candidates, score


def _page(
    db: Session,
    matches: Select[tuple[Job]],
    sort: str,
    page: int,
    page_size: int,
    score: ColumnElement[Any] | None = None,
    rank_order: tuple[ColumnElement[Any], ...] = (),
    projected_rows: dict[UUID, RowMapping] | None = None,
) -> tuple[list[Job], int]:
    ordered_by = list(rank_order)
    if score is not None and sort in {"relevance", "match"}:
        ordered_by.append(score.desc())
    date = Job.posted_at if sort == "posted" else Job.last_verified_at
    ordered_by.extend((date.desc().nulls_last(), Job.first_seen_at.desc(), Job.id.asc()))
    statement = (
        matches.add_columns(func.count().over())
        .order_by(*ordered_by)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = db.execute(statement).all()
    if projected_rows is not None:
        projected_rows.clear()
        projected_rows.update((row[0].id, row._mapping) for row in rows)
    if rows:
        return [row[0] for row in rows], rows[0][-1]
    if page == 1:
        return [], 0
    return [], db.scalar(select(func.count()).select_from(matches.subquery())) or 0


def _hybrid_page(
    db: Session,
    candidates: Select[tuple[Job]],
    lexical: Select[tuple[Job]],
    keyword_score: ColumnElement[int],
    query: str,
    sort: str,
    page: int,
    page_size: int,
    embedder: JobEmbedder,
    rank_order: tuple[ColumnElement[Any], ...],
    projected_rows: dict[UUID, RowMapping] | None,
) -> tuple[list[Job], int] | None:
    eligible = (
        public_embedding_scope(candidates)
        .join(
            JobEmbedding,
            and_(
                JobEmbedding.job_id == Job.id, JobEmbedding.snapshot_id == Job.current_snapshot_id
            ),
        )
        .where(
            JobEmbedding.embedding_model == embedder.model,
            JobEmbedding.dimension == embedder.dimension,
        )
    )
    if not db.scalar(select(eligible.with_only_columns(Job.id).exists())):
        return None
    query_vector = validated_embedding(embedder.embed(query), embedder.dimension)
    # Materialization removes incompatible models/dimensions before evaluating pgvector distance.
    embeddings = (
        eligible.with_only_columns(Job.id.label("job_id"), JobEmbedding.embedding)
        .cte("eligible_job_embeddings")
        .prefix_with("MATERIALIZED", dialect="postgresql")
    )
    nearest = (
        select(
            embeddings.c.job_id,
            func.min(embeddings.c.embedding.cosine_distance(query_vector)).label("distance"),
        )
        .group_by(embeddings.c.job_id)
        .subquery()
    )
    semantic_rank = (
        select(
            nearest.c.job_id,
            func.row_number()
            .over(order_by=(nearest.c.distance.asc(), nearest.c.job_id.asc()))
            .label("position"),
        )
        .where(nearest.c.distance <= COSINE_DISTANCE_LIMIT)
        .subquery()
    )
    keyword_rank = lexical.with_only_columns(
        Job.id.label("job_id"),
        func.row_number()
        .over(
            order_by=(keyword_score.desc(), Job.last_verified_at.desc().nulls_last(), Job.id.asc())
        )
        .label("position"),
    ).subquery()
    ranks = union_all(select(keyword_rank), select(semantic_rank)).subquery()
    fused = (
        select(
            ranks.c.job_id,
            func.sum(literal(1.0) / (RRF_RANK_CONSTANT + ranks.c.position)).label("relevance"),
        )
        .group_by(ranks.c.job_id)
        .subquery()
    )
    matches = candidates.join(fused, Job.id == fused.c.job_id)
    return _page(db, matches, sort, page, page_size, fused.c.relevance, rank_order, projected_rows)


def ranked_jobs(
    db: Session,
    candidates: Select[tuple[Job]],
    query: str,
    *,
    sort: str,
    page: int,
    page_size: int,
    embedder: JobEmbedder | None,
    rank_order: tuple[ColumnElement[Any], ...] = (),
    projected_rows: dict[UUID, RowMapping] | None = None,
) -> tuple[list[Job], int, SemanticStatus]:
    """Rank an unpaginated Job select that already enforces access and hard filters."""
    candidates = candidates.order_by(None)
    query = query.replace("\x00", " ").strip()
    if not query:
        jobs, total = _page(
            db,
            candidates,
            sort,
            page,
            page_size,
            rank_order=rank_order,
            projected_rows=projected_rows,
        )
        return jobs, total, "not_requested"

    lexical, keyword_score = _keyword_candidates(candidates, query)
    if embedder is not None and db.get_bind().dialect.name == "postgresql":
        try:
            with db.begin_nested():
                hybrid = _hybrid_page(
                    db,
                    candidates,
                    lexical,
                    keyword_score,
                    query,
                    sort,
                    page,
                    page_size,
                    embedder,
                    rank_order,
                    projected_rows,
                )
            if hybrid is not None:
                jobs, total = hybrid
                return jobs, total, "active"
        except (EmbeddingUnavailable, SQLAlchemyError):
            # The savepoint restores the scoped keyword path after a semantic SQL error.
            pass
    jobs, total = _page(
        db, lexical, sort, page, page_size, keyword_score, rank_order, projected_rows
    )
    return jobs, total, "keyword_only"
