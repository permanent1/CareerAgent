from alembic import context

from app.core.config import Settings
from app.db import (
    accounts,  # noqa: F401 - register account metadata for Alembic
    admin,  # noqa: F401 - register operations metadata
    job_actions,  # noqa: F401 - register job actions metadata
    jobs,  # noqa: F401 - register jobs metadata for Alembic
    learning,  # noqa: F401 - register learning metadata
    research,  # noqa: F401 - register research runtime metadata
    resumes,  # noqa: F401 - register resume and matching models
)
from app.db.engine import Base, create_database_engine

settings = Settings()
if settings.database_url is None:
    raise RuntimeError("Set DATABASE_URL before running Alembic.")

database_url = settings.database_url.get_secret_value()


if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_database_engine(database_url, settings.health_timeout_seconds)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
