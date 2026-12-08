import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.engine import create_database_engine
from app.integrations.job_files import JobFiles
from app.services.cn_job_feed import import_feed, load_feed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import approved mainland China jobs from a local recruitment feed"
    )
    parser.add_argument("--feed", required=True, type=Path, help="Operator-approved JSON feed file")
    args = parser.parse_args(argv)
    try:
        settings = Settings()
        feed = load_feed(args.feed)
    except (OSError, ValueError):
        print(
            "Invalid configuration or China jobs feed. Check README.md for the feed format.",
            file=sys.stderr,
        )
        return 2
    if settings.database_url is None:
        print("DATABASE_URL is required for the China jobs importer", file=sys.stderr)
        return 2
    if not (
        settings.object_storage_endpoint
        and settings.object_storage_access_key
        and settings.object_storage_secret_key
    ):
        print(
            "Object storage endpoint and credentials are required for job snapshots",
            file=sys.stderr,
        )
        return 2
    engine = None
    try:
        engine = create_database_engine(
            settings.database_url.get_secret_value(), settings.health_timeout_seconds
        )
        result = import_feed(engine, feed, JobFiles(settings))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("China jobs feed database operation failed", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    assert result is not None
    print(json.dumps(asdict(result), default=str))
    return int(result.status != "succeeded")


if __name__ == "__main__":
    raise SystemExit(main())
