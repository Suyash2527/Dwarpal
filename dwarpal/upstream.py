"""The connection from Dwarpal to a tool server, plus the box that server runs in.

The tool server is a separate process with an empty environment (no keys, no
API tokens). `DWARPAL_SANDBOX` picks how tight the box is:

  docker   a container with no network, read-only code, no capabilities
  netns    Linux only: a private network namespace, so there is no network
  process  a plain child process with a stripped environment
  auto     netns where the system allows it, otherwise process (default)
"""

from __future__ import annotations

import asyncio
import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
_UNSHARE = ["unshare", "--user", "--map-current-user", "--net", "--"]


@functools.cache
def sandbox_kind() -> str:
    want = os.environ.get("DWARPAL_SANDBOX", "auto")
    if want in {"docker", "process"}:
        return want
    if sys.platform.startswith("linux") and shutil.which("unshare"):
        ok = subprocess.run([*_UNSHARE, "true"], capture_output=True).returncode == 0
        if ok:
            return "netns"
    if want == "netns":
        raise RuntimeError("DWARPAL_SANDBOX=netns, but this system does not allow network namespaces")
    return "process"


def company_command(root: Path, env: dict[str, str]) -> StdioServerParameters:
    root = root.resolve()
    kind = sandbox_kind()
    if kind == "docker":
        image = os.environ.get("DWARPAL_SANDBOX_IMAGE", "dwarpal")
        cmd = ["docker", "run", "--rm", "-i", "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--memory", "256m", "--pids-limit", "64", "--tmpfs", "/tmp"]
        if hasattr(os, "getuid"):
            cmd += ["--user", f"{os.getuid()}:{os.getgid()}"]
        if runtime := os.environ.get("DWARPAL_SANDBOX_RUNTIME"):  # e.g. runsc for gVisor
            cmd += ["--runtime", runtime]
        for k, v in env.items():
            cmd += ["-e", f"{k}={v}"]
        cmd += ["-v", f"{root}:/company", "--entrypoint", "python", image, "-m", "dwarpal.company.server", "--root", "/company"]
        return StdioServerParameters(command=cmd[0], args=cmd[1:])
    cmd = [sys.executable, "-m", "dwarpal.company.server", "--root", str(root)]
    if kind == "netns":
        cmd = [*_UNSHARE, *cmd]
    return StdioServerParameters(command=cmd[0], args=cmd[1:], env={**env, "PYTHONPATH": str(ROOT)}, cwd=str(ROOT))


class Upstream:
    """Keeps one MCP client open in its own task, so any task may use it."""

    def __init__(self, server: Any) -> None:
        self._server = server
        self._client: Client | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    async def start(self) -> "Upstream":
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        async def hold() -> None:
            try:
                async with Client(self._server, cache=None, read_timeout_seconds=20) as client:
                    self._client = client
                    ready.set_result(None)
                    await self._stop.wait()
            except BaseException as exc:  # noqa: BLE001
                if not ready.done():
                    ready.set_exception(RuntimeError(f"tool server did not start: {exc!r}"))
                elif not isinstance(exc, asyncio.CancelledError):
                    self._client = None
            finally:
                self._client = None

        self._task = asyncio.create_task(hold())
        await ready
        return self

    @property
    def alive(self) -> bool:
        return self._client is not None

    def _need(self) -> Client:
        if self._client is None:
            raise RuntimeError("tool server is not running")
        return self._client

    async def tools(self) -> list[dict[str, Any]]:
        out, cursor = [], None
        while True:
            page = await self._need().list_tools(cursor=cursor)
            out += [t.model_dump(by_alias=True, mode="json", exclude_none=True) for t in page.tools]
            cursor = page.next_cursor
            if not cursor:
                return out

    async def call(self, name: str, args: dict[str, Any], meta: dict[str, Any] | None = None) -> tuple[str, bool]:
        r = await self._need().call_tool(name, args, meta=meta)  # type: ignore[arg-type]
        text = "\n".join(c.text for c in r.content if getattr(c, "type", "") == "text")
        return text, bool(r.is_error)

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await asyncio.wait([self._task], timeout=5)
            if not self._task.done():
                self._task.cancel()
