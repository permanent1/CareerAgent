from collections.abc import Callable
from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.domain.health import CheckStatus
from app.repositories.database import check_postgres


def check_redis(settings: Settings) -> None:
    assert settings.redis_url is not None
    with Redis.from_url(
        settings.redis_url.get_secret_value(),
        socket_connect_timeout=settings.health_timeout_seconds,
        socket_timeout=settings.health_timeout_seconds,
        retry=Retry(NoBackoff(), 0),
    ) as client:
        client.ping()


def check_object_storage(settings: Settings) -> None:
    assert settings.object_storage_access_key is not None
    assert settings.object_storage_secret_key is not None
    client = boto3.client(
        "s3",
        endpoint_url=settings.object_storage_endpoint,
        aws_access_key_id=settings.object_storage_access_key.get_secret_value(),
        aws_secret_access_key=settings.object_storage_secret_key.get_secret_value(),
        region_name=settings.object_storage_region,
        config=Config(
            connect_timeout=settings.health_timeout_seconds,
            read_timeout=settings.health_timeout_seconds,
            retries={"total_max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )
    with closing(client):
        client.head_bucket(Bucket=settings.object_storage_bucket)


def check_dependencies(settings: Settings) -> dict[str, CheckStatus]:
    probes: tuple[tuple[str, bool, Callable[[Settings], None]], ...] = (
        ("postgres", bool(settings.database_url), check_postgres),
        ("redis", bool(settings.redis_url), check_redis),
        (
            "object_storage",
            bool(
                settings.object_storage_endpoint
                and settings.object_storage_access_key
                and settings.object_storage_secret_key
            ),
            check_object_storage,
        ),
    )
    results: dict[str, CheckStatus] = {}
    for name, configured, probe in probes:
        if not configured:
            results[name] = "unconfigured"
            continue
        try:
            probe(settings)
        except (SQLAlchemyError, RedisError, BotoCoreError, ClientError, OSError, ValueError):
            results[name] = "unavailable"
        else:
            results[name] = "ok"
    return results
