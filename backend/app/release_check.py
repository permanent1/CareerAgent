import json
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.engine import create_database_engine
from app.db.jobs import Job, JobSource
from app.repositories.jobs import visible_jobs
from app.services.health import check_dependencies


def report(settings: Settings) -> dict:
    checks = check_dependencies(settings)
    data = {
        "environment": settings.app_env,
        "checks": dict(checks),
        "smtp": "configured" if settings.smtp_host else "unconfigured",
        "research_model": "configured" if settings.llm_api_base_url else "local",
        "embeddings": "configured" if settings.job_embedding_search_enabled else "disabled",
        "authorized_sources": None,
        "verified_open_jobs": None,
    }
    data["checks"].update(schema="unavailable", checkpointer="unavailable")
    if checks["postgres"] != "ok":
        return data

    expected = set(
        ScriptDirectory.from_config(
            Config(Path(__file__).resolve().parents[1] / "alembic.ini")
        ).get_heads()
    )
    engine = create_database_engine(
        settings.database_url.get_secret_value(), settings.health_timeout_seconds
    )
    try:
        with engine.connect() as connection:
            if connection.scalar(text("SELECT to_regclass('alembic_version') IS NOT NULL")):
                installed = set(connection.scalars(text("SELECT version_num FROM alembic_version")))
                data["checks"]["schema"] = "ok" if installed == expected else "out_of_date"
            if connection.scalar(
                text("""
                    SELECT to_regclass('careeragent_checkpoints.checkpoints') IS NOT NULL
                        AND to_regclass('careeragent_checkpoints.checkpoint_blobs') IS NOT NULL
                        AND to_regclass('careeragent_checkpoints.checkpoint_writes') IS NOT NULL
                """)
            ):
                data["checks"]["checkpointer"] = "ok"
            if data["checks"]["schema"] == "ok":
                data["authorized_sources"] = connection.scalar(
                    select(func.count())
                    .select_from(JobSource)
                    .where(
                        JobSource.market == "CN",
                        JobSource.enabled,
                        JobSource.license_status == "approved",
                        JobSource.access_policy.contains({"public_listing_allowed": True}),
                    )
                )
                data["verified_open_jobs"] = connection.scalar(
                    visible_jobs(None, "public")
                    .where(
                        Job.is_listed,
                        Job.verification_status == "open_confirmed",
                        Job.last_verified_at >= text("now() - interval '7 days'"),
                        (Job.deadline_at.is_(None) | (Job.deadline_at >= text("now()"))),
                    )
                    .with_only_columns(func.count())
                )
    except SQLAlchemyError:
        data["checks"]["schema"] = "unavailable"
    finally:
        engine.dispose()
    return data


def main() -> None:
    try:
        settings = Settings()
    except ValidationError:
        print(json.dumps({"checks": {"settings": "invalid"}}))
        raise SystemExit(1) from None
    data = report(settings)
    print(json.dumps(data, ensure_ascii=False))
    raise SystemExit(0 if all(value == "ok" for value in data["checks"].values()) else 1)


if __name__ == "__main__":
    main()
