"""HTTP transport for MCP — mounts a JSON-RPC endpoint on a HawkAPI app."""

from __future__ import annotations

import json
from typing import Any

from hawkapi.requests.request import Request
from hawkapi.responses.json_response import JSONResponse
from hawkapi.responses.response import Response

from hawkapi_mcp._server import MCPServer


def mount_mcp(
    app: Any,
    *,
    path: str = "/mcp",
    server_name: str | None = None,
    server_version: str | None = None,
    include_only: set[str] | None = None,
    exclude: set[str] | None = None,
) -> MCPServer:
    """Mount an MCP JSON-RPC endpoint at *path*.

    Every HawkAPI route (except those in *exclude* or outside *include_only*)
    becomes an MCP tool. ``POST {path}`` accepts a single JSON-RPC request or
    a batch and returns the matching response shape.

    Example::

        from hawkapi import HawkAPI
        from hawkapi_mcp import mount_mcp

        app = HawkAPI()

        @app.get("/users/{user_id:int}")
        async def get_user(user_id: int): ...

        mount_mcp(app)  # serves /mcp
    """
    server = MCPServer(
        app,
        server_name=server_name,
        server_version=server_version,
        include_only=include_only,
        exclude=exclude,
    )

    async def mcp_handler(request: Request) -> Response | JSONResponse:
        if request.method.upper() != "POST":
            return _error_response(
                "Only POST is supported on this MCP endpoint.",
                status=405,
            )
        try:
            payload: Any = json.loads(await request.body())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _error_response("Malformed JSON body.")
        if isinstance(payload, list):
            responses: list[dict[str, Any]] = []
            for item in payload:
                resp = await server.handle(item if isinstance(item, dict) else {})
                if resp is not None:
                    responses.append(resp)
            return JSONResponse(responses)
        if isinstance(payload, dict):
            resp = await server.handle(payload)
            if resp is None:
                return Response(status_code=204)
            return JSONResponse(resp)
        return _error_response("Body must be a JSON object or array.")

    app.add_route(path, mcp_handler, methods={"POST"}, include_in_schema=False)
    return server


def _error_response(message: str, *, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": message}},
        status_code=status,
    )


__all__ = ["mount_mcp"]
