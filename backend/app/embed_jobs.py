import argparse
import sys
from hashlib import sha256
from uuid import UUID

from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.jobs import Job, JobEmbedding, JobSource
from app.integrations.job_embeddings import (
    EmbeddingUnavailable,
    JobEmbedder,
    embedding_provider,
    validated_embedding,
)
from app.repositories.job_retrieval import authorized_embedding_sources, public_embedding_scope

INDEX_BATCH_SIZE = 100
MAX_CORPUS_CHARACTERS = 3000


def index_public_job(db: Session, source_id: UUID, job_id: UUID, embedder: JobEmbedder) -> bool:
    """Index a current snapshot of an approved public job in the caller's transaction."""
    # Hold the source's authorization and the job's current snapshot through the outbound call.
    source = db.scalar(
        authorized_embedding_sources()
        .where(JobSource.id == source_id)
        .with_for_update(read=True, of=JobSource)
    )
    if source is None:
        return False
    job = db.scalar(
        public_embedding_scope(
            select(Job).where(Job.id == job_id, Job.source_id == source_id)
        ).with_for_update(of=Job)
    )
    if job is None:
        return False
    parts = (job.title, job.company_name, job.description_summary, "、".join(job.skills))
    content = "\n".join(part.strip() for part in parts if part and part.strip())
    content = content[:MAX_CORPUS_CHARACTERS]
    if not content:
        return False
    text_hash = sha256(content.encode("utf-8")).hexdigest()
    existing = db.execute(
        select(JobEmbedding.dimension, JobEmbedding.text_hash).where(
            JobEmbedding.snapshot_id == job.current_snapshot_id,
            JobEmbedding.embedding_model == embedder.model,
            JobEmbedding.chunk_index == 0,
        )
    ).one_or_none()
    if existing == (embedder.dimension, text_hash):
        return False
    vector = validated_embedding(embedder.embed(content), embedder.dimension)
    row = insert(JobEmbedding).values(
        job_id=job.id,
        snapshot_id=job.current_snapshot_id,
        embedding_model=embedder.model,
        dimension=embedder.dimension,
        embedding=vector,
        chunk_index=0,
        text_hash=text_hash,
    )
    db.execute(
        row.on_conflict_do_update(
            index_elements=[
                JobEmbedding.snapshot_id,
                JobEmbedding.embedding_model,
                JobEmbedding.chunk_index,
            ],
            set_={
                "dimension": row.excluded.dimension,
                "embedding": row.excluded.embedding,
                "text_hash": row.excluded.text_hash,
                "updated_at": func.now(),
            },
        )
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="为授权公开岗位的当前快照构建语义索引")
    parser.add_argument("--source-id", required=True, type=UUID)
    args = parser.parse_args()
    settings = Settings()
    embedder = embedding_provider(settings)
    if settings.database_url is None or embedder is None:
        parser.error("请配置数据库连接和岗位嵌入模型 HTTPS 接口")
    engine = create_engine(
        settings.database_url.get_secret_value(),
        connect_args={"connect_timeout": settings.health_timeout_seconds},
    )
    indexed = 0
    try:
        with Session(engine) as db:
            with db.begin():
                source = db.scalar(
                    authorized_embedding_sources()
                    .with_only_columns(JobSource.id)
                    .where(JobSource.id == args.source_id)
                )
            if source is None:
                parser.error("来源须启用并拥有明确的嵌入授权")
            jobs = public_embedding_scope(select(Job).where(Job.source_id == source))
            batch_query = jobs.with_only_columns(Job.id).order_by(Job.id).limit(INDEX_BATCH_SIZE)
            after_id = None
            while True:
                current_batch = (
                    batch_query.where(Job.id > after_id) if after_id is not None else batch_query
                )
                with db.begin():
                    ids = db.scalars(current_batch).all()
                if not ids:
                    break
                for job_id in ids:
                    with db.begin():
                        changed = index_public_job(db, source, job_id, embedder)
                    indexed += changed
                after_id = ids[-1]
    except (EmbeddingUnavailable, SQLAlchemyError):
        print(f"岗位语义索引中断，已写入 {indexed} 条。可重新运行继续。", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"岗位语义索引完成，已写入 {indexed} 条。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
