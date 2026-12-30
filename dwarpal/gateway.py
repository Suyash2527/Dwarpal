"""Dwarpal as an MCP server. Any MCP client can connect with no code changes.

It offers the approved tools under their own names, plus `dwarpal_result`, so
an agent can collect the result of a call that a person approved later. Every
call goes through the same `Guard` the dashboard shows.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

import mcp_types as types
from mcp import StdioServerParameters
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import __version__
from .guard import Guard, Outcome, Session

RESULT_TOOL = types.Tool(
    name="dwarpal_result",
    description="Get the result of a call that Dwarpal held, once a person has approved it. Takes the request id, such as H-1A2B3C.",
    input_schema={"type": "object", "properties": {"request": {"type": "string"}}, "required": ["request"], "additionalProperties": False},
)

Resolve = Callable[[Any], Awaitable[tuple[Guard, Session, dict[str, Outcome]]]]


def build(resolve: Resolve) -> Server:
    """`resolve` maps a request to its guard, its session and its approved results."""

    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        guard, _, _ = await resolve(ctx)
        tools = [types.Tool.model_validate(t) for t in await guard.visible_tools()]
        return types.ListToolsResult(tools=[*tools, RESULT_TOOL])

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        guard, session, results = await resolve(ctx)
        args = params.arguments or {}
        if params.name == RESULT_TOOL.name:
            done = results.get(str(args.get("request")))
            text = done.text if done else "Not decided yet, or turned down. Do not wait for it."
            return _reply(text, done is None or done.action != "allow")
        out = await guard.call(session, params.name, args)
        return _reply(out.text, out.action != "allow" or out.error)

    return Server("dwarpal", version=__version__, on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def _reply(text: str, error: bool) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


async def serve_stdio(data_dir: Path, command: str | None, task: str) -> None:
    """`python -m dwarpal gateway`: protect one MCP server for one local agent."""
    from .approvals import Approvals
    from .audit import Audit
    from .company import data
    from .keys import load_or_create, public_b64
    from .pins import Pins
    from .policy import Policy
    from .store import Store
    from .upstream import Upstream, company_command

    chain = "stdiogateway0"
    root = data_dir / "gateway"
    key = load_or_create(data_dir / "keys" / "dwarpal.pem")
    if command:
        parts = shlex.split(command, posix=sys.platform != "win32")
        server: Any = StdioServerParameters(command=parts[0], args=parts[1:])
        directory = json.loads((root / "directory.json").read_text("utf-8")) if (root / "directory.json").exists() else {}
    else:
        if not (root / "company" / "company.db").exists():
            data.seed(root / "company")
        server = company_command(root / "company", {"DWARPAL_PUBLIC_KEY": public_b64(key), "DWARPAL_AUDIENCE": chain})
        directory = data.DIRECTORY
    up = await Upstream(server).start()
    pins = Pins(root / "tools.lock.json", key)
    if not (root / "tools.lock.json").exists():
        pins.approve(await up.tools())
        print("Dwarpal: approved this server's tools on first use.", file=sys.stderr)
    store = Store(data_dir / "dwarpal.db")
    guard = Guard(chain=chain, key=key, upstream=up, policy=Policy(), pins=pins, audit=Audit(store, key, data_dir / "anchors"),
                  approvals=Approvals(store), directory=directory)
    session, results = Session(agent=os.environ.get("DWARPAL_AGENT", "MCP client"), task=task), {}

    async def resolve(ctx: Any) -> tuple[Guard, Session, dict[str, Outcome]]:
        return guard, session, results

    mcp = build(resolve)
    try:
        async with stdio_server() as (read, write):
            await mcp.run(read, write, mcp.create_initialization_options())
    finally:
        await up.stop()


def main_stdio(data_dir: Path, command: str | None, task: str) -> None:
    asyncio.run(serve_stdio(data_dir, command, task))
