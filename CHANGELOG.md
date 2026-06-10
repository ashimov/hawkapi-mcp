# Changelog

## 0.3.0 — 2026-06-10

Hardens the `/mcp` bridge against credential exposure and broken access control.

- **Breaking:** `mount_mcp()` now raises `RuntimeError` when mounting `/mcp`
  without `dependencies=[...]` unless `allow_unauthenticated=True` is passed
  explicitly — previously this was only a silent warning, leaving an
  unauthenticated endpoint that can invoke every route (CWE-306, OWASP A01).
- **Security:** the outer `/mcp` request's `Authorization` / `Cookie` headers and
  real client address are forwarded into the synthetic inner ASGI dispatch, so
  route-level `Depends(auth)` sees the originating credentials instead of the
  bridge. `dispatch_tool()` gains `extra_headers=` (CWE-285, OWASP A01).
- **Security:** credential-bearing inner-response headers (`set-cookie`,
  `authorization`, `x-*-token`, `x-*-secret`) are stripped from MCP tool results
  before reaching the client; `strip_response_headers={...}` adds more
  (CWE-200, OWASP A01).
- `cache_ttl_seconds=` re-derives the tool catalog after the given interval so
  stale or removed routes stop being dispatchable; default remains cache-for-
  process-lifetime with `invalidate_tools()` for manual refresh (CWE-672).
- `cookie` parameters are excluded from generated tool input schemas so session
  credentials are not exposed as ordinary tool inputs (CWE-522, OWASP A07).

## 0.2.0 — 2026-05-16

- URL-encode path and query params; reject CR/LF/NUL in argument and header values.
- Reject unfilled `{...}` path placeholders.
- `mount_mcp(dependencies=...)` forwards auth dependencies to `POST /mcp`.
- `max_batch` (default 100) and `max_body_bytes` (default 1 MiB) limits on `/mcp`.
- JSON nesting depth capped at 64.
- Warn at mount time when neither `include_only` nor `exclude` is set.
- `asyncio.Lock` around `tools/list` cache population.
- `dispatch_tool(client=...)`; default scope client is now `("mcp-bridge", 0)` instead of `127.0.0.1`.

## [0.1.0] - 2026-05-16

Initial release.

### Added

- `mount_mcp(app, path="/mcp", ...)` — adds a JSON-RPC endpoint that exposes every HawkAPI route as an MCP tool.
- `MCPServer` — transport-agnostic JSON-RPC core (initialize / ping / tools/list / tools/call / notifications).
- OpenAPI 3.1 → tool conversion. `operationId` is the tool name; missing IDs synthesised from method + path.
- Path / query / header / cookie params + JSON body merged into a single input schema with namespaced keys.
- `include_only` / `exclude` filters by tool name.
- Batch JSON-RPC requests supported.
- Internal ASGI dispatch — tool calls run against the same app instance, so all middleware / auth / DI apply.

[0.1.0]: https://github.com/Hawk-API/hawkapi-mcp/releases/tag/v0.1.0
