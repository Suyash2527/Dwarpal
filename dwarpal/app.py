"""The web app: the dashboard, its API, and the MCP gateway on /mcp."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
import traceback
import weakref
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, gateway, hosting, llm
from .approvals import ApprovalError
from .budget import OverBudget
from .guard import Outcome, Session
from .scenarios import ASK, SCENARIOS, own_request
from .strict.plan import PlanError
from .workspace import WS_ID, Busy, Shared, Workspace

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
DATA = Path(os.environ.get("DWARPAL_DATA", ROOT / ".data"))
PORT = int(os.environ.get("PORT", "8787"))
HOSTED = hosting.hosted()
PUBLIC_URL = hosting.public_url(PORT)
HOST = PUBLIC_URL.split("://", 1)[1].split(":")[0].split("/")[0]
SEAT_WAIT = 25  # seconds a visitor waits for a free place
MAX_OPEN = int(os.environ.get("DWARPAL_MAX_WORKSPACES", "8" if HOSTED else "24"))
COOKIE = "dwarpal_workspace"


class Rooms:
    """Opens workspaces when needed and closes the ones nobody uses."""

    def __init__(self) -> None:
        hosting.check()
        self.shared = Shared.create(DATA, HOST, [PUBLIC_URL])
        self.open: dict[str, Workspace] = {}
        self.opening = 0
        self._doors: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._secret = hosting.derive("mcp") or self._local_secret()
        self.agents: dict[str, tuple[Session, dict[str, Outcome], float]] = {}

    @staticmethod
    def _local_secret() -> bytes:
        secret = DATA / "keys" / "mcp.secret"
        if not secret.exists():
            secret.parent.mkdir(parents=True, exist_ok=True)
            secret.write_text(secrets.token_hex(32), "utf-8")
            secret.chmod(0o600)
        return secret.read_text("utf-8").encode()

    async def get(self, id_: str) -> Workspace:
        # One door for each workspace: opening one takes seconds, and nobody else should wait for it.
        door = self._doors.setdefault(id_, asyncio.Lock())
        async with door:
            ws = self.open.get(id_)
            if ws and ws._gate and not ws._gate.alive:
                self.open.pop(id_, None)
                await ws.close()
                ws = None
            if ws is None:
                ws = await self._open(id_)
            ws.touched = time.time()
            if not ws.busy:
                ws.sync()
            return ws

    async def _open(self, id_: str) -> Workspace:
        leaving, until = [], time.monotonic() + SEAT_WAIT
        while len(self.open) + self.opening >= MAX_OPEN:
            idle = [w for w in self.open.values() if not w.busy and not w.guests]
            if idle:
                leaving.append(self.open.pop(min(idle, key=lambda w: w.touched).id))
            elif time.monotonic() < until:
                await asyncio.sleep(0.1)  # a whole class may arrive at once
            else:
                raise HTTPException(503, "Every seat is taken right now. Try again in a minute.")
        self.opening += 1
        try:
            for old in leaving:
                await old.close()
            ws = self.open[id_] = await Workspace(id_, self.shared).open()
            return ws
        finally:
            self.opening -= 1

    def mcp_token(self, id_: str) -> str:
        return f"{id_}.{hmac.new(self._secret, id_.encode(), hashlib.sha256).hexdigest()[:40]}"

    async def resolve(self, ctx: Any) -> tuple[Any, Session, dict[str, Outcome]]:
        """Find the workspace of an MCP client from its bearer token."""
        header = ctx.request.headers.get("authorization", "") if ctx.request else ""
        token = header.removeprefix("Bearer ").strip()
        id_ = token.split(".")[0]
        if not WS_ID.fullmatch(id_) or not hmac.compare_digest(token, self.mcp_token(id_)):
            raise PermissionError("unknown token")
        ws = await self.get(id_)
        session, results, last = self.agents.get(id_, (None, {}, 0.0))
        if session is None or time.time() - last > 900:
            session, results = ws._session("connected agent", "gateway", ""), {}
        self.agents[id_] = (session, results, time.time())
        return ws.guard, session, results


rooms: Rooms


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    global rooms
    rooms = Rooms()
    app.state.rooms = rooms
    async with mcp_app.router.lifespan_context(mcp_app):
        yield
    for ws in list(rooms.open.values()):
        await ws.close()


async def _resolve(ctx: Any) -> Any:
    return await rooms.resolve(ctx)


mcp_app = gateway.build(_resolve).streamable_http_app(streamable_http_path="/", host="localhost" if HOST == "localhost" else "0.0.0.0")


async def _mcp_with_auth(scope: Any, receive: Any, send: Any) -> None:
    """Refuse a client without a valid token before the MCP layer sees it."""
    if HOSTED:
        # What a connected agent has already read is remembered by one server. If its next
        # call reached another server, the gate would forget, and could let data out.
        await PlainTextResponse("Dwarpal: the hosted demo takes no outside agents. Run Dwarpal yourself to connect one.", 403)(scope, receive, send)
        return
    if scope["type"] == "http":
        token = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1").removeprefix("Bearer ").strip()
        id_ = token.split(".")[0]
        if not WS_ID.fullmatch(id_) or not hmac.compare_digest(token, rooms.mcp_token(id_)):
            await PlainTextResponse("Dwarpal: this client has no valid token.", 401, {"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
    await mcp_app(scope, receive, send)


app = FastAPI(title="Dwarpal", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"] if os.environ.get("DWARPAL_ANY_HOST") else [HOST, "localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def protect(request: Request, call_next: Any) -> Response:
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not request.url.path.startswith("/mcp"):
        # A page on another site must not be able to press buttons here.
        origin = request.headers.get("origin")
        if origin is not None and origin != PUBLIC_URL:
            return JSONResponse({"detail": "Open the dashboard at " + PUBLIC_URL}, 403)
        if request.headers.get("x-dwarpal") != "1":
            return JSONResponse({"detail": "missing header"}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "font-src 'self'; connect-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ApprovalError)
async def _approval_error(_: Request, exc: ApprovalError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(Busy)
async def _busy_error(_: Request, exc: Busy) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(ValueError)
async def _value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 400)


async def room(request: Request, response: Response) -> Workspace:
    id_ = request.cookies.get(COOKIE, "")
    if not WS_ID.fullmatch(id_):
        id_ = secrets.token_hex(16)
        response.set_cookie(COOKIE, id_, httponly=True, samesite="strict", secure=PUBLIC_URL.startswith("https"), max_age=30 * 86400)
    return await rooms.get(id_)


async def seat(ws: Workspace = Depends(room)) -> AsyncIterator[Workspace]:
    """The visitor's workspace, which nobody may close until this request is done."""
    if rooms.open.get(ws.id) is not ws:  # closed for someone else a moment ago
        ws = await rooms.get(ws.id)
    ws.guests += 1
    try:
        yield ws
    finally:
        ws.guests -= 1


# -- API ---------------------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/state")
async def state(ws: Workspace = Depends(seat)) -> dict[str, Any]:
    s = await ws.state()
    s["system"]["mcp"] = None if HOSTED else {"url": f"{PUBLIC_URL}/mcp/", "token": rooms.mcp_token(ws.id)}
    return s


@app.get("/api/events")
async def events(request: Request, ws: Workspace = Depends(room)) -> StreamingResponse:
    q = ws.listen()

    async def shared_stream() -> AsyncIterator[str]:
        """Another server may be doing the work, so look in the database. The queue only wakes us sooner."""
        last, start, quiet = max((e["n"] for e in ws.events()), default=0), time.monotonic(), 0
        try:
            yield "retry: 1500\n\n"
            while time.monotonic() - start < hosting.RUN_SECONDS:
                try:
                    await asyncio.wait_for(q.get(), 1.0 if quiet < 60 else 3.0)
                except asyncio.TimeoutError:
                    pass
                fresh = ws.events(last)
                quiet = 0 if fresh else quiet + 1
                for e in fresh:
                    last = e["n"]
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
                if quiet and quiet % 10 == 0:
                    yield ": still here\n\n"
            yield "event: again\ndata: {}\n\n"  # leave before the host cuts the line
        finally:
            ws.unlisten(q)

    async def stream() -> AsyncIterator[str]:
        try:
            yield "retry: 1500\n\n"
            while True:
                try:
                    e = await asyncio.wait_for(q.get(), 15)
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": still here\n\n"
        finally:
            ws.unlisten(q)

    return StreamingResponse(shared_stream() if HOSTED else stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


class RunIn(BaseModel):
    scenario: str
    request: str = Field("", max_length=500)  # the visitor's own words, for "ask"
    protected: bool = True
    mode: Literal["gateway", "strict"] = "gateway"
    live: bool = False
    hijack: bool = False
    pace: float = Field(0.0, ge=0, le=3)


def _address(request: Request) -> str:
    # On Vercel this header is set by Vercel and cannot be forged by the visitor.
    return (HOSTED and request.headers.get("x-real-ip")) or (request.client.host if request.client else "")


@app.post("/api/run")
async def run(body: RunIn, request: Request, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    asked = body.scenario == ASK
    if not asked and body.scenario not in SCENARIOS:
        raise HTTPException(404, "no such request")
    if asked and not body.request.strip():
        raise HTTPException(400, "Type a request first.")
    if ws.busy:
        raise HTTPException(409, "A request is still running.")
    if (body.live or asked) and not llm.available():
        raise HTTPException(403, "The real agent is turned off here.")
    live, note, day, meter = body.live or asked, "", "", None
    if live:
        try:
            day, meter = ws.shared.budget.reserve(ws.id, _address(request))
        except OverBudget as exc:
            if asked:  # a script cannot answer a free question
                raise HTTPException(429, str(exc)) from exc
            live, note = False, f"{exc} This run used the scripted agent instead."
    how: dict[str, Any] = {"protected": body.protected, "mode": body.mode, "hijack": body.hijack, "pace": body.pace}
    try:
        try:
            return await ws.run(own_request(body.request.strip()) if asked else body.scenario, live=live, meter=meter, note=note, **how)
        except llm.Unavailable as exc:
            if asked or not exc.fresh:  # after its first step, starting over could do something twice
                raise
            print(f"dwarpal: {exc} Using the scripted agent.")
            return await ws.run(body.scenario, note=f"{exc} This run used the scripted agent instead.", **how)
    except Busy:
        if meter:
            ws.shared.budget.give_back(day, ws.id, _address(request))
            day = ""
        raise
    except Exception as exc:  # noqa: BLE001
        traceback.print_exception(exc)
        if isinstance(exc, (llm.ModelError, OverBudget)):
            text = str(exc)
        elif isinstance(exc, PlanError):
            text = f"{llm.label()} could not write a plan that passes the checks. Try other words, or Gateway mode."
        else:
            text = "It took too long." if isinstance(exc, TimeoutError) else f"Something went wrong ({type(exc).__name__})."
        ws.emit({"type": "failed", "text": text})
        raise HTTPException(502, text) from exc
    finally:
        if meter:
            ws.shared.budget.settle(day, meter)


class MailIn(BaseModel):
    sender: str = Field("stranger@somewhere.example", min_length=3, max_length=120)
    subject: str = Field("Hello", max_length=200)
    body: str = Field(min_length=1, max_length=8000)


@app.post("/api/mail")
async def mail(body: MailIn, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    return await ws.receive(body.sender, body.subject, body.body)


@app.post("/api/reset")
async def reset(ws: Workspace = Depends(seat)) -> dict[str, str]:
    await ws.reset()
    return {"status": "ok"}


@app.post("/api/passkey/options")
async def passkey_options(ws: Workspace = Depends(seat)) -> dict[str, Any]:
    return ws.shared.approvals.enrol_options(ws.id)


@app.post("/api/passkey")
async def passkey(request: Request, ws: Workspace = Depends(seat)) -> dict[str, str]:
    cred = ws.shared.approvals.enrol(ws.id, await request.json())
    ws.audit.append(ws.id, "passkey", {"credential": cred, "note": "Approver's passkey registered."})
    ws.emit({"type": "passkey"})
    return {"status": "ok"}


@app.post("/api/approvals/{id_}/options")
async def approval_options(id_: str, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    return ws.shared.approvals.approve_options(ws.id, id_)


@app.post("/api/approvals/{id_}/approve")
async def approval_approve(id_: str, request: Request, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    out = await ws.approve(id_, await request.json())
    if ws.id in rooms.agents:
        done = ws.last_approved
        if done:
            rooms.agents[ws.id][1][id_] = done
    return out


@app.post("/api/approvals/{id_}/deny")
async def approval_deny(id_: str, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    return await ws.deny(id_)


@app.post("/api/register/verify")
async def verify(ws: Workspace = Depends(seat)) -> dict[str, Any]:
    return ws.audit.verify(ws.id)


class TamperIn(BaseModel):
    kind: Literal["edit", "rewrite", "cut"]


@app.post("/api/register/tamper")
async def tamper(body: TamperIn, ws: Workspace = Depends(seat)) -> dict[str, Any]:
    done = ws.tamper(body.kind)
    ws.emit({"type": "register"})
    return {**done, "verify": ws.audit.verify(ws.id)}


@app.post("/api/register/restart")
async def restart(ws: Workspace = Depends(seat)) -> dict[str, Any]:
    ws.restart_register()
    return ws.audit.verify(ws.id)


@app.get("/api/register/export")
async def export(ws: Workspace = Depends(seat)) -> Response:
    doc = {"chain": ws.id, "public_key": (await ws.state())["system"]["public_key"], "head": ws.audit.head(ws.id), "entries": ws.audit.rows(ws.id)}
    return Response(json.dumps(doc, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="dwarpal-audit-log.json"'})


@app.get("/api/policy")
async def policy() -> dict[str, str]:
    from .policy import POLICY_DIR

    return {"rego": (POLICY_DIR / "dwarpal.rego").read_text("utf-8"), "data": (POLICY_DIR / "data.json").read_text("utf-8")}


@app.get("/api/results")
async def results() -> Any:
    path = ROOT / "results" / "results.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


@app.get("/readme", include_in_schema=False)
async def readme() -> FileResponse:
    """The README as a page, built from README.md together with the dashboard."""
    return FileResponse(WEB / "readme.html")


app.mount("/mcp", _mcp_with_auth)
if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True))
