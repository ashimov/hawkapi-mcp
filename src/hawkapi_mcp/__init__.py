"""hawkapi-mcp — MCP (Model Context Protocol) server for HawkAPI.

Exports every HawkAPI route as an MCP tool. Plug a compatible AI agent into
the mounted endpoint and it can call your API directly.

```python
from hawkapi import HawkAPI
from hawkapi_mcp import mount_mcp

app = HawkAPI()
# /mcp MUST be protected: pass dependencies=[...] to require auth, or
# allow_unauthenticated=True to opt out explicitly (dev / upstream auth).
mount_mcp(app, dependencies=[...])  # serves POST /mcp
```
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from hawkapi_mcp._mount import mount_mcp
from hawkapi_mcp._server import MCP_PROTOCOL_VERSION, MCPServer

try:
    __version__ = version("hawkapi-mcp")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"

__all__ = [
    "MCPServer",
    "MCP_PROTOCOL_VERSION",
    "__version__",
    "mount_mcp",
]
