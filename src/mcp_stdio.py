"""Standalone stdio MCP server entrypoint (`python -m src.mcp_stdio`)."""

from __future__ import annotations

import asyncio
import json
import logging
import sys

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import build_llm_provider
from src.core.incremental_summarizer import IncrementalPromptConfig
from src.core.mcp_service import MeetingMcpService, _jsonrpc_error
from src.core.summarizer import MeetingSummarizer
from src.shared.config import load_config


def _configure_stderr_logging() -> None:
    """Route all logs to stderr so stdout remains a clean JSON-RPC 2.0 stream."""
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def build_stdio_mcp_service(config_path: str | None = None) -> tuple[MeetingMcpService, SqliteStorageRepo]:
    """Initialize standalone SQLite WAL + LLM summarizer + MCP service for stdio mode."""
    cfg = load_config(config_path)
    repo = SqliteStorageRepo(cfg.storage.db_path)
    repo.initialize()
    llm = build_llm_provider(cfg)
    summarizer = MeetingSummarizer(
        llm=llm,
        repo=repo,
        default_detail_level=cfg.llm.summary_detail_level,
        incremental_config=IncrementalPromptConfig.from_llm_config(cfg.llm),
    )
    service = MeetingMcpService(
        repo=repo,
        summarizer=summarizer,
        export_dir=cfg.storage.export_dir,
        active_session_getter=None,
        summary_updated_publisher=None,
    )
    return service, repo


async def run_stdio_loop(service: MeetingMcpService) -> None:
    """Read newline-delimited JSON-RPC 2.0 requests from stdin and emit responses to stdout."""
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    while True:
        raw_line = await asyncio.to_thread(sys.stdin.readline)
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        resp = await service.handle_jsonrpc_message(payload)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> None:
    _configure_stderr_logging()
    service, repo = build_stdio_mcp_service()
    try:
        asyncio.run(run_stdio_loop(service))
    finally:
        repo.close()


if __name__ == "__main__":
    main()
