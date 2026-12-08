from sqlalchemy import text

from app.core.config import Settings
from app.db.engine import create_database_engine


def check_postgres(settings: Settings) -> None:
    assert settings.database_url is not None
    engine = create_database_engine(
        settings.database_url.get_secret_value(), settings.health_timeout_seconds
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    finally:
        engine.dispose()
