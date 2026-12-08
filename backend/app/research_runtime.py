import argparse
import asyncio
import logging
import os

from app.core.config import Settings
from app.core.telemetry import configure
from app.workers.runtime import run


def main() -> None:
    parser = argparse.ArgumentParser(description="CareerAgent research runtime")
    parser.add_argument(
        "role", choices=["init-checkpoints", "worker", "scheduler", "ingestion-worker"]
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("arq.worker").setLevel(logging.WARNING)
    settings = Settings()
    if args.role != "init-checkpoints":
        configure(settings, f"careeragent-research-{args.role}")
    try:
        with asyncio.Runner(
            loop_factory=asyncio.SelectorEventLoop if os.name == "nt" else None
        ) as runner:
            runner.run(run(args.role, settings))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass


if __name__ == "__main__":
    main()
