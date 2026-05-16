"""MCP JSON-RPC server core. Transport-agnostic — see ``_mount`` for HTTP."""

from __future__ import annotations

import json
from typing import Any

from hawkapi_mcp._dispatch import dispatch_tool
from hawkapi_mcp._tools import openapi_to_tools

MCP_PROTOCOL_VERSION = "2025-06-18"

_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603


class MCPServer:
    """Stateless MCP server that exposes a HawkAPI app's routes as tools.

    Methods supported (subset of the spec sufficient for tool execution):

    * ``initialize``
    * ``ping``
    * ``tools/list``
    * ``tools/call``
    """

    def __init__(
        self,
        app: Any,
        *,
        server_name: str | None = None,
        server_version: str | None = None,
        include_only: set[str] | None = None,
        exclude: set[str] | None = None,
    ) -> None:
        self._app = app
        self._name = server_name or getattr(app, "title", "hawkapi-mcp")
        self._version = server_version or getattr(app, "version", "0.0.0")
        self._include_only = include_only
        self._exclude = exclude
        self._tools_cache: list[dict[str, Any]] | None = None

    def _tools(self) -> list[dict[str, Any]]:
        if self._tools_cache is None:
            spec = self._app.openapi() if hasattr(self._app, "openapi") else {}
            self._tools_cache = openapi_to_tools(
                spec, include_only=self._include_only, exclude=self._exclude
            )
        return self._tools_cache

    def invalidate_tools(self) -> None:
        self._tools_cache = None

    async def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC message. ``None`` for valid notifications."""
        if not isinstance(request, dict):  # pyright: ignore[reportUnnecessaryIsInstance]
            return _error(None, _INVALID_REQUEST, "Request must be a JSON object")
        if request.get("jsonrpc") != "2.0":
            return _error(request.get("id"), _INVALID_REQUEST, "jsonrpc must be '2.0'")
        method = request.get("method")
        msg_id = request.get("id")
        params = request.get("params") or {}
        if not isinstance(method, str):
            return _error(msg_id, _INVALID_REQUEST, "method must be a string")
        if not isinstance(params, dict):
            return _error(msg_id, _INVALID_PARAMS, "params must be an object")

        # Notification — no id, no response expected.
        is_notification = msg_id is None and "id" not in request

        try:
            result = await self._dispatch_method(method, params)
        except _RpcError as exc:
            if is_notification:
                return None
            return _error(msg_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            if is_notification:
                return None
            return _error(msg_id, _INTERNAL_ERROR, f"Internal error: {exc!r}")

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    async def _dispatch_method(self, method: str, params: dict[str, Any]) -> Any:
        if method == "initialize":
            return {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self._name, "version": self._version},
            }
        if method == "ping":
            return {}
        if method == "notifications/initialized":
            return {}
        if method == "tools/list":
            return {"tools": [_external_tool(t) for t in self._tools()]}
        if method == "tools/call":
            return await self._call_tool(params)
        raise _RpcError(_METHOD_NOT_FOUND, f"Unknown method: {method}")

    async def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str):
            raise _RpcError(_INVALID_PARAMS, "'name' is required")
        if not isinstance(arguments, dict):
            raise _RpcError(_INVALID_PARAMS, "'arguments' must be an object")
        tool = next((t for t in self._tools() if t["name"] == name), None)
        if tool is None:
            raise _RpcError(_METHOD_NOT_FOUND, f"Tool '{name}' not found")
        meta = tool["_meta"]
        status, body, headers = await dispatch_tool(
            self._app, meta["method"], meta["path"], arguments
        )
        is_error = status >= 400
        return {
            "content": [
                {"type": "text", "text": _decode_body(body, headers)},
            ],
            "isError": is_error,
            "structuredContent": {
                "status": status,
                "headers": headers,
            },
        }


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _external_tool(tool: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": tool["name"],
        "description": tool["description"],
        "inputSchema": tool["inputSchema"],
    }


def _decode_body(body: bytes, headers: dict[str, str]) -> str:
    ctype = headers.get("content-type", "")
    if "application/json" in ctype:
        try:
            return json.dumps(json.loads(body.decode("utf-8")), ensure_ascii=False)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body.decode("utf-8", errors="replace")
    return body.decode("utf-8", errors="replace")


__all__ = ["MCPServer", "MCP_PROTOCOL_VERSION"]
