import logging

import uvicorn

from app.core.config import Settings
from app.core.telemetry import configure
from app.main import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = Settings()
    configure(settings, "careeragent-api")
    uvicorn.run(
        create_app(settings), host=settings.api_host, port=settings.api_port, access_log=False
    )


if __name__ == "__main__":
    main()
