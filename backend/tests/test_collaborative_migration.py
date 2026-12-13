import importlib
import os
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_collaborative_migration_preserves_existing_users_and_is_reversible():
    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a disposable PostgreSQL database")
    module = importlib.import_module(
        "app.db.migrations.versions.0013_collaborative_recommendations"
    )
    engine = create_engine(url)
    schema = "migration_test_" + uuid4().hex
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                connection.execute(text("CREATE TABLE profiles (user_id uuid PRIMARY KEY)"))
                connection.execute(
                    text(
                        "CREATE TABLE saved_jobs "
                        "(job_id uuid, user_id uuid, created_at timestamptz)"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE applications (job_id uuid, user_id uuid, is_archived boolean)"
                    )
                )
                identifier = uuid4()
                connection.execute(text("INSERT INTO profiles VALUES (:id)"), {"id": identifier})
                with Operations.context(MigrationContext.configure(connection)):
                    module.upgrade()
                assert connection.execute(
                    text("SELECT user_id, collaborative_recommendations FROM profiles")
                ).one() == (identifier, False)
                assert len(inspect(connection).get_indexes("saved_jobs", schema=schema)) == 1
                with Operations.context(MigrationContext.configure(connection)):
                    module.downgrade()
                assert connection.scalar(text("SELECT user_id FROM profiles")) == identifier
                assert [
                    c["name"] for c in inspect(connection).get_columns("profiles", schema=schema)
                ] == ["user_id"]
                assert inspect(connection).get_indexes("saved_jobs", schema=schema) == []
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
