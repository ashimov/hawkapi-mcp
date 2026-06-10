"""HTTP transport for MCP — mounts a JSON-RPC endpoint on a HawkAPI app."""

from __future__ import annotations

import json
import warnings
from typing import Any

from hawkapi.requests.request import Request
from hawkapi.responses.json_response import JSONResponse
from hawkapi.responses.response import Response

from hawkapi_mcp._server import MCPServer

_MAX_JSON_DEPTH = 64

# Outer-request headers forwarded into the synthetic inner ASGI call so that
# inner-route auth dependencies see the real caller's credentials.
_FORWARDED_HEADERS = ("authorization", "cookie")


def mount_mcp(
    app: Any,
    *,
    path: str = "/mcp",
    server_name: str | None = None,
    server_version: str | None = None,
    include_only: set[str] | None = None,
    exclude: set[str] | None = None,
    dependencies: list[Any] | None = None,
    allow_unauthenticated: bool = False,
    max_batch: int = 100,
    max_body_bytes: int = 1_048_576,
    cache_ttl_seconds: float | None = None,
    strip_response_headers: set[str] | None = None,
) -> MCPServer:
    """Mount an MCP JSON-RPC endpoint at *path*.

    Every HawkAPI route (except those in *exclude* or outside *include_only*)
    becomes an MCP tool. ``POST {path}`` accepts a single JSON-RPC request or
    a batch and returns the matching response shape.

    Parameters
    ----------
    dependencies:
        Optional list of HawkAPI dependencies (e.g. auth) attached to the
        ``POST {path}`` route. The ``/mcp`` endpoint exposes every route, so it
        MUST be protected: if *dependencies* is ``None`` and
        *allow_unauthenticated* is ``False`` (the default), :func:`mount_mcp`
        raises ``RuntimeError`` at mount time rather than silently exposing an
        unauthenticated endpoint.
    allow_unauthenticated:
        Explicit opt-in to mount ``/mcp`` with no auth dependencies. Intended
        for local development or deployments where auth is enforced upstream.
        Defaults to ``False``.
    max_batch:
        Maximum number of items in a JSON-RPC batch request. Defaults to 100.
    max_body_bytes:
        Maximum accepted request body size in bytes. Defaults to 1 MiB.
    cache_ttl_seconds:
        If set, the tool catalog is re-derived from ``app.openapi()`` after this
        many seconds, so routes removed/disabled at runtime stop being
        dispatchable. Defaults to ``None`` (cache forever; call
        :meth:`MCPServer.invalidate_tools` to refresh manually).
    strip_response_headers:
        Extra response header names (case-insensitive) to strip from the
        ``structuredContent`` returned to the agent, on top of the built-in
        credential blocklist (``set-cookie``, ``authorization``, ``x-*-token``,
        ``x-*-secret``).

    Example::

        from hawkapi import HawkAPI
        from hawkapi_mcp import mount_mcp

        app = HawkAPI()

        @app.get("/users/{user_id:int}")
        async def get_user(user_id: int): ...

        # /mcp MUST be protected — attach auth or opt out explicitly.
        mount_mcp(app, dependencies=[...])  # serves /mcp
    """
    if include_only is None and exclude is None:
        warnings.warn(
            "mount_mcp() exposes every route by default. "
            "Pass include_only=... or exclude=... to limit attack surface, "
            "and dependencies=[...] to require auth on /mcp.",
            stacklevel=2,
        )

    if dependencies is None and not allow_unauthenticated:
        raise RuntimeError(
            "mount_mcp() refuses to expose an unauthenticated /mcp endpoint. "
            "Pass dependencies=[...] to require auth on the route, or set "
            "allow_unauthenticated=True to explicitly opt out (e.g. local dev "
            "or auth enforced upstream). The /mcp endpoint MUST be protected: "
            "it can invoke every route and the synthetic inner ASGI call "
            "bypasses middleware-only auth."
        )

    server = MCPServer(
        app,
        server_name=server_name,
        server_version=server_version,
        include_only=include_only,
        exclude=exclude,
        cache_ttl_seconds=cache_ttl_seconds,
        strip_response_headers=strip_response_headers,
    )

    async def mcp_handler(request: Request) -> Response | JSONResponse:
        if request.method.upper() != "POST":
            return _error_response(
                "Only POST is supported on this MCP endpoint.",
                status=405,
            )

        # Reject oversized bodies early via Content-Length when honest.
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                return _error_response("Invalid Content-Length.", status=400)
            if declared > max_body_bytes:
                return _error_response("Request body too large.", status=413)

        body = await request.body()
        if len(body) > max_body_bytes:
            return _error_response("Request body too large.", status=413)

        try:
            payload: Any = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _error_response("Malformed JSON body.")
        except RecursionError:
            return _error_response("JSON nesting too deep.")

        if _json_depth(payload) > _MAX_JSON_DEPTH:
            return _error_response("JSON nesting too deep.")

        # Propagate the real caller's credentials and address into the synthetic
        # inner ASGI call so inner-route Depends(auth) sees the originating
        # request rather than the bridge.
        forwarded = _forwarded_headers(request)
        client = _client_addr(request)

        if isinstance(payload, list):
            if len(payload) > max_batch:
                return _error_response("Batch too large.", status=400)
            responses: list[dict[str, Any]] = []
            for item in payload:
                resp = await server.handle(
                    item if isinstance(item, dict) else {},
                    extra_headers=forwarded,
                    client=client,
                )
                if resp is not None:
                    responses.append(resp)
            return JSONResponse(responses)
        if isinstance(payload, dict):
            resp = await server.handle(payload, extra_headers=forwarded, client=client)
            if resp is None:
                return Response(status_code=204)
            return JSONResponse(resp)
        return _error_response("Body must be a JSON object or array.")

    app.add_route(
        path,
        mcp_handler,
        methods={"POST"},
        include_in_schema=False,
        dependencies=dependencies,
    )
    return server


def _json_depth(value: Any, _depth: int = 0) -> int:
    """Return the maximum nesting depth of a JSON-decoded value.

    Iterative-ish recursion bounded by Python's stack; the caller still wraps
    json.loads in ``except RecursionError`` for the parsing side.
    """
    if _depth > _MAX_JSON_DEPTH:
        return _depth
    if isinstance(value, dict):
        if not value:
            return _depth
        return max(_json_depth(v, _depth + 1) for v in value.values())
    if isinstance(value, list):
        if not value:
            return _depth
        return max(_json_depth(v, _depth + 1) for v in value)
    return _depth


def _forwarded_headers(request: Request) -> list[tuple[bytes, bytes]]:
    """Extract credential headers from the outer /mcp request to forward inward."""
    forwarded: list[tuple[bytes, bytes]] = []
    for name in _FORWARDED_HEADERS:
        value = request.headers.get(name)
        if value:
            try:
                forwarded.append((name.encode("latin-1"), value.encode("latin-1")))
            except UnicodeEncodeError:
                continue
    return forwarded


def _client_addr(request: Request) -> tuple[str, int] | None:
    """Best-effort extraction of the real client (host, port) from the request."""
    client = getattr(request, "client", None)
    if client is None:
        return None
    host = getattr(client, "host", None)
    port = getattr(client, "port", None)
    if host is None:
        return None
    return (str(host), int(port) if port is not None else 0)


def _error_response(message: str, *, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": message}},
        status_code=status,
    )


__all__ = ["mount_mcp"]
