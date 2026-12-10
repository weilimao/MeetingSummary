"""FastAPI Streamable HTTP transport router for the Meeting Summary MCP server."""

from __future__ import annotations

import secrets
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from src.api.container import AppContainer
from src.core.mcp_service import _jsonrpc_error


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def normalize_mcp_path(path: str) -> str:
    cleaned = "/" + (path or "/mcp").strip().strip("/")
    return "/mcp" if cleaned == "/" else cleaned


def _verify_mcp_auth(request: Request, expected_token: str) -> None:
    token = expected_token.strip()
    if not token:
        return
    auth_header = request.headers.get("authorization", "")
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        raise HTTPException(status_code=401, detail="缺少 MCP Bearer Token 认证头")
    provided = auth_header[len(prefix) :].strip()
    if not secrets.compare_digest(provided, token):
        raise HTTPException(status_code=401, detail="MCP Bearer Token 无效")


def create_mcp_router(endpoint_path: str = "/mcp") -> APIRouter:
    """Create FastAPI router exposing MCP JSON-RPC 2.0 over Streamable HTTP."""
    route_path = normalize_mcp_path(endpoint_path)
    router = APIRouter(tags=["mcp"])

    @router.post(route_path)
    async def handle_mcp_post(request: Request) -> Response:
        c = _get_container(request)
        if not c.config.mcp.enabled:
            raise HTTPException(status_code=503, detail="MCP 服务已在配置中禁用")
        _verify_mcp_auth(request, c.config.mcp.auth_token)

        try:
            payload = await request.json()
        except Exception as exc:
            return JSONResponse(
                content=_jsonrpc_error(None, -32700, f"Parse error: {exc}"),
                status_code=400,
            )

        response_payload = await c.mcp_service.handle_jsonrpc_message(payload)
        if response_payload is None:
            return Response(status_code=202)
        return JSONResponse(content=response_payload, status_code=200)

    @router.get(route_path)
    async def handle_mcp_get(request: Request) -> Response:
        c = _get_container(request)
        if not c.config.mcp.enabled:
            raise HTTPException(status_code=503, detail="MCP 服务已在配置中禁用")
        _verify_mcp_auth(request, c.config.mcp.auth_token)

        accept = request.headers.get("accept", "").lower()
        if "text/event-stream" in accept:
            return Response(status_code=405, headers={"Allow": "POST, DELETE"})

        return JSONResponse(
            content={
                "name": c.mcp_service.server_name,
                "transport": "streamable-http",
                "endpoint": route_path,
                "tools": [t["name"] for t in c.mcp_service.get_tool_definitions()],
            }
        )

    @router.delete(route_path)
    async def handle_mcp_delete(request: Request) -> Response:
        c = _get_container(request)
        if not c.config.mcp.enabled:
            raise HTTPException(status_code=503, detail="MCP 服务已在配置中禁用")
        _verify_mcp_auth(request, c.config.mcp.auth_token)
        return Response(status_code=204)

    return router
