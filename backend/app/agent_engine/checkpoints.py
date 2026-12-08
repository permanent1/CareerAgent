from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from sqlalchemy.engine import make_url

from app.core.config import Settings

CHECKPOINT_SCHEMA = "careeragent_checkpoints"


@asynccontextmanager
async def connection(settings: Settings) -> AsyncIterator[AsyncConnection[DictRow]]:
    if settings.database_url is None:
        raise RuntimeError("Set DATABASE_URL for the research runtime.")
    url = make_url(settings.database_url.get_secret_value()).set(drivername="postgresql")
    async with await AsyncConnection.connect(
        url.render_as_string(hide_password=False),
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        connect_timeout=settings.health_timeout_seconds,
        options=f"-c search_path={CHECKPOINT_SCHEMA} -c statement_timeout=10000",
    ) as conn:
        yield conn


def saver(conn: AsyncConnection[DictRow]) -> AsyncPostgresSaver:
    return AsyncPostgresSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))


async def initialize(settings: Settings) -> None:
    async with connection(settings) as conn:
        await conn.execute("SELECT pg_advisory_lock(7420526005)")
        await conn.execute("CREATE SCHEMA IF NOT EXISTS careeragent_checkpoints")
        await saver(conn).setup()


async def check_initialized(settings: Settings) -> None:
    async with connection(settings) as conn:
        result = await (
            await conn.execute(
                "SELECT to_regclass('careeragent_checkpoints.checkpoints') IS NOT NULL AS available"
            )
        ).fetchone()
        if not result or not result["available"]:
            raise RuntimeError("Initialize the research checkpointer before starting the worker.")
