"""Application entrypoint for running the local meeting assistant server."""

from __future__ import annotations

import logging
import uvicorn

from src.api.container import AppContainer
from src.api.server import create_app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    container = AppContainer.create()
    app = create_app(container=container)
    uvicorn.run(
        app,
        host=container.config.server.host,
        port=container.config.server.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
