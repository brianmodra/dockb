"""The public MCP application — one route, bearer-gated, read-only tools.

``create_mcp_app`` builds the application the public listener serves: an MCP
server carrying the manuscript tools, whose endpoint is the only route, at ``/mcp``,
with bearer verification in front of it and a lifespan that starts the MCP
session manager. It mounts no manuscript router and serves no editor shell.
See this package's ``README.md`` and ``README_mcp_auth.md`` §5.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, InputRequiredResult
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount

from dockb.infrastructure.mcp.auth import BearerAuthMiddleware, get_prompt_id, take_tool_call
from dockb.infrastructure.mcp.prompt_tokens import MAX_TOOL_CALLS, PromptTokenIssuer
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools

logger = logging.getLogger(__name__)

_NO_CALLS_LEFT = (
    "this prompt has no tool calls left: call no more tools, answer from what you have already read, "
    "and say that the answer may be incomplete"
)


class ManuscriptServer(MCPServer):
    """The MCP server, which refuses a call when the token of the request has none left."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        # A count inside the tools would miss a call that names no tool or has invalid arguments.
        if not take_tool_call():
            logger.warning("MCP call refused: prompt %s has made all its %d calls", get_prompt_id(), MAX_TOOL_CALLS)
            raise ToolError(_NO_CALLS_LEFT)
        return await super().call_tool(name, arguments, context)


def create_mcp_app(
    issuer: PromptTokenIssuer,
    *,
    allowed_hosts: Sequence[str],
    readers: ManuscriptReaders,
) -> Starlette:
    """Return the ASGI application the public listener serves.

    *issuer* verifies the per-prompt bearer token on every request;
    *allowed_hosts* is the list of ``Host`` values the MCP transport will
    answer (see ``README_mcp_auth.md`` §8.5); *readers* is what the
    manuscript tools read through, owner-scoped to the token's account.
    """
    mcp = ManuscriptServer("DockB")
    mount_tools(mcp, readers)
    security = TransportSecuritySettings(allowed_hosts=list(allowed_hosts))
    mcp_app = mcp.streamable_http_app(transport_security=security)

    @asynccontextmanager
    async def lifespan(_application: Starlette) -> AsyncIterator[None]:
        # Mounting a sub-application disables its built-in lifespan, so the
        # session manager is started here, for the lifetime of this host app.
        async with mcp.session_manager.run():
            yield

    return Starlette(
        routes=[Mount("/", app=mcp_app)],
        middleware=[Middleware(BearerAuthMiddleware, issuer=issuer)],
        lifespan=lifespan,
    )
