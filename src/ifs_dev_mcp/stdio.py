"""Serve the MCP server on stdin/stdout, letting a fallback `initialize` win over a stale probe.

A 2026-07-28 client (Claude Code) opens with a `server/discover` probe. If the answer
doesn't come in time it gives up on it and sends `initialize` on the same connection. The
MCP SDK lets the client's first request pick the protocol for the whole connection, so a
server that starts slowly (the onefile exe takes several seconds to unpack) reads the
stale probe first, locks the connection to 2026-07-28 and refuses the `initialize` with
-32022. The client then fails to connect.

So when the first request isn't `initialize`, look briefly for a second one. If it's an
`initialize`, it goes first and the connection uses the handshake protocol. The probe
still gets its (error) answer, which the client ignores.
"""

from __future__ import annotations

import contextvars
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.stdio import stdio_server
from mcp.shared._context_streams import ContextReceiveStream
from mcp.shared.message import SessionMessage
from mcp_types import JSONRPCRequest

# How long to wait for an `initialize` behind a first request that isn't one. A client
# that is still waiting for its probe's answer sends nothing more, so for it this only
# delays the first answer. A client that gave up has already sent `initialize`, which
# is in the pipe and arrives at once.
HANDSHAKE_GRACE = 0.25

_Envelope = tuple[contextvars.Context, Any]


def _request_method(item: Any) -> str | None:
    if isinstance(item, SessionMessage) and isinstance(item.message, JSONRPCRequest):
        return item.message.method
    return None


async def _receive(stream: ContextReceiveStream[Any]) -> _Envelope | None:
    try:
        item = await stream.receive()
    except (anyio.EndOfStream, anyio.ClosedResourceError):
        return None
    return (stream.last_context or contextvars.copy_context(), item)


async def _initialize_first(read_stream: ContextReceiveStream[Any], send: Any) -> None:
    """Relay `read_stream` to `send`, putting a fallback `initialize` ahead of a first probe."""
    async with send:
        first = await _receive(read_stream)
        if first is None:
            return
        opening = [first]
        if _request_method(first[1]) not in (None, "initialize"):
            with anyio.move_on_after(HANDSHAKE_GRACE):
                second = await _receive(read_stream)
                if second is not None:
                    opening.append(second)
            if len(opening) == 2 and _request_method(opening[1][1]) == "initialize":
                opening.reverse()
        for envelope in opening:
            await send.send(envelope)
        while (envelope := await _receive(read_stream)) is not None:
            await send.send(envelope)


async def serve_stdio(server: MCPServer) -> None:
    """What `MCPServer.run()` does for stdio, with `_initialize_first` in front of the server."""
    lowlevel = server._lowlevel_server
    send, receive = anyio.create_memory_object_stream[_Envelope](0)
    async with stdio_server() as (read_stream, write_stream):
        async with anyio.create_task_group() as tg:
            tg.start_soon(_initialize_first, read_stream, send)
            await lowlevel.run(ContextReceiveStream(receive), write_stream, lowlevel.create_initialization_options())
            tg.cancel_scope.cancel()


def run_stdio(server: MCPServer) -> None:
    anyio.run(serve_stdio, server)
