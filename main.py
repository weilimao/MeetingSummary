"""Application entrypoint for running the local meeting assistant server or stdio MCP."""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
import sys
from typing import Optional
import uvicorn

from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.paths import get_data_root, is_isolated_data_mode


def _configure_logging(headless_server: bool = True) -> None:
    """Configure console or file logging safely even in windowless Windows executables."""
    handlers: list[logging.Handler] = []
    if headless_server and (sys.stdout is None or sys.stderr is None):
        log_dir = get_data_root() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "server.log"
        stream_file = log_file.open("a", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = stream_file
        if sys.stderr is None:
            sys.stderr = stream_file
        handlers.append(logging.StreamHandler(stream_file))
    elif is_isolated_data_mode():
        log_dir = get_data_root() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.StreamHandler(sys.stderr))
        handlers.append(logging.FileHandler(log_dir / "server.log", encoding="utf-8"))
    else:
        handlers.append(logging.StreamHandler(sys.stderr))

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser shared by source and frozen executables."""
    parser = argparse.ArgumentParser(description="AI 会议笔记本地服务与 MCP 入口")
    parser.add_argument("--host", default=None, help="Override server bind host")
    parser.add_argument("--port", type=int, default=None, help="Override server bind port")
    parser.add_argument("--config", default=None, help="Optional path to config.yaml")
    parser.add_argument(
        "--mcp-stdio",
        action="store_true",
        help="Run standalone JSON-RPC 2.0 MCP server over stdin/stdout",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> None:
    args = build_arg_parser().parse_args(argv)
    if args.mcp_stdio:
        from src.mcp_stdio import _configure_stderr_logging, build_stdio_mcp_service, run_stdio_loop

        _configure_stderr_logging()
        service, repo = build_stdio_mcp_service(args.config)
        try:
            asyncio.run(run_stdio_loop(service))
        finally:
            repo.close()
        return

    _configure_logging(headless_server=True)
    cfg_path = Path(args.config) if args.config else None
    container = AppContainer.create(config_path=cfg_path)
    if args.host:
        container.config.server.host = args.host
    if args.port:
        container.config.server.port = args.port
        for origin in (f"http://127.0.0.1:{args.port}", f"http://localhost:{args.port}"):
            if origin not in container.config.server.cors_origins:
                container.config.server.cors_origins.append(origin)
    app = create_app(container=container)
    host = container.config.server.host
    port = container.config.server.port
    use_colors = bool(sys.stdout and hasattr(sys.stdout, "isatty") and sys.stdout.isatty())
    uv_config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="info",
        use_colors=use_colors,
    )
    server = uvicorn.Server(uv_config)
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
    server.run()


if __name__ == "__main__":
    main()
