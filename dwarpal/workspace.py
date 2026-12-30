"""One visitor's private copy of the demo: company, register, passkey, gate.

On a laptop there is usually one. When the demo is hosted, each browser gets
its own, so visitors never see or disturb each other.
"""

from __future__ import annotations

import asyncio
import functools
import json
import re
import secrets
import shutil
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

from . import llm
from .agents import WorstCaseAgent
from .approvals import Approvals
from .audit import Audit
from .budget import Budget, Meter
from .canon import canon
from .company import data
from .detect import CLASS_NAMES, find_classes, hidden_text, injection_signal
from .guard import Guard, Outcome, Session
from .hosting import LEASE_SECONDS, RUN_SECONDS, hosted
from .keys import load_or_create, public_b64
from .labels import Label
from .pins import Pins
from .policy import Policy
from .scenarios import SCENARIOS, Scenario
from .store import Store
from .strict.plan import PlanError, Runner, Stopped
from .strict.reader import hijacked_reader, pattern_reader
from .upstream import Upstream, company_command, sandbox_kind

WS_ID = re.compile(r"[a-z0-9]{12,40}")
KEEP_EVENTS = 400
KEEP_DAYS = 14


class Busy(Exception):
    """Another request is changing this workspace, here or on another server."""


@dataclass
class Shared:
    """Things every workspace uses."""

    root: Path
    store: Store
    policy: Policy
    approvals: Approvals
    budget: Budget
    hosted: bool = False

    @classmethod
    def create(cls, root: Path, rp_id: str = "localhost", origins: list[str] | None = None) -> "Shared":
        root.mkdir(parents=True, exist_ok=True)
        store = Store(root / "dwarpal.db")
        shared = cls(root, store, Policy(), Approvals(store, rp_id, origins), Budget(store), hosted())
        if shared.hosted:
            shared.forget_old()
        return shared

    def forget_old(self) -> None:
        """Delete everything about visitors who have not come back for two weeks."""
        with self.store.tx() as db:
            old = [r[0] for r in db.execute("SELECT chain FROM snapshots WHERE touched<?", (time.time() - KEEP_DAYS * 86400,)).fetchall()]
            for chain in old:
                for table in ("audit", "heads", "approvals", "passkeys", "enrolments", "events", "leases", "snapshots"):
                    db.execute(f"DELETE FROM {table} WHERE chain=?", (chain,))


@dataclass
class Workspace:
    id: str
    shared: Shared
    guard: Guard = field(init=False)
    touched: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        assert WS_ID.fullmatch(self.id)
        self.root = self.shared.root / "workspaces" / self.id
        self.company = self.root / "company"
        self.key = load_or_create(self.shared.root / "keys" / "dwarpal.pem")
        self.audit = Audit(self.shared.store, self.key, None if self.shared.hosted else self.shared.root / "anchors")
        self.pins = Pins(self.root / "tools.lock.json", self.key)
        self._listeners: set[asyncio.Queue[dict[str, Any]]] = set()
        self._recent: deque[dict[str, Any]] = deque(maxlen=KEEP_EVENTS)
        self._waiting: dict[str, asyncio.Future[Outcome]] = {}
        self._sessions: dict[str, Session] = {}
        self._busy = asyncio.Lock()
        self._gate: Upstream | None = None
        self._n = 0
        self._version = 0  # of the company data this server holds
        self.last_approved: Outcome | None = None
        self.guests = 0  # requests using it right now

    # -- life cycle --------------------------------------------------------------

    async def open(self) -> "Workspace":
        if not (self.company / "company.db").exists():
            data.seed(self.company)
        env = {"DWARPAL_PUBLIC_KEY": public_b64(self.key), "DWARPAL_AUDIENCE": self.id}
        self._gate = await Upstream(company_command(self.company, env)).start()
        if not self.pins.load():
            self.pins.approve(await self._gate.tools())
        self.guard = Guard(
            chain=self.id, key=self.key, upstream=self._gate, policy=self.shared.policy, pins=self.pins,
            audit=self.audit, approvals=self.shared.approvals, directory=data.DIRECTORY, emit=self.emit)
        return self

    async def close(self) -> None:
        for f in self._waiting.values():
            f.cancel()
        if self._gate:
            await self._gate.stop()

    async def reset(self) -> None:
        """A clean company. The register and the approver's passkey are kept."""
        async with self.exclusive(wait=20):
            if self._gate:
                await self._gate.stop()
            shutil.rmtree(self.root, ignore_errors=True)
            self._sessions.clear()
            await self.open()
            self.audit.append(self.id, "reset", {"note": "Demo company restored to its starting state."})
            self.save()
        self.emit({"type": "reset"})

    # -- sharing the work with other servers --------------------------------------

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    @asynccontextmanager
    async def exclusive(self, wait: float = 0.0) -> AsyncIterator[None]:
        """Only one request changes a workspace at a time, on any server."""
        async with self._busy:
            if not self.shared.hosted:
                yield
                return
            owner, until = secrets.token_hex(8), time.monotonic() + wait
            while not self._lease(owner):
                if time.monotonic() >= until:
                    raise Busy("A request is still running.")
                await asyncio.sleep(0.5)
            renewing = asyncio.create_task(self._renew(owner))
            try:
                self.sync()
                yield
            finally:
                renewing.cancel()
                with self.shared.store.tx() as db:
                    db.execute("DELETE FROM leases WHERE chain=? AND owner=?", (self.id, owner))

    def _lease(self, owner: str) -> bool:
        now = time.time()
        with self.shared.store.tx() as db:
            db.execute("DELETE FROM leases WHERE chain=? AND expires<?", (self.id, now))
            return db.execute("INSERT INTO leases (chain, owner, expires) VALUES (?,?,?) ON CONFLICT (chain) DO NOTHING",
                              (self.id, owner, now + LEASE_SECONDS)).rowcount == 1

    async def _renew(self, owner: str) -> None:
        while True:
            await asyncio.sleep(LEASE_SECONDS / 4)
            try:
                with self.shared.store.tx() as db:
                    db.execute("UPDATE leases SET expires=? WHERE chain=? AND owner=?", (time.time() + LEASE_SECONDS, self.id, owner))
            except Exception as exc:  # noqa: BLE001
                print(f"dwarpal: could not renew a lease: {type(exc).__name__}")  # there are three more tries

    def sync(self) -> None:
        """Catch up with what another server did to this company."""
        if not self.shared.hosted:
            return
        with self.shared.store.tx() as db:
            row = db.execute("SELECT version FROM snapshots WHERE chain=?", (self.id,)).fetchone()
            if row is None:
                db.execute("INSERT INTO snapshots (chain, version, body, touched) VALUES (?,?,?,?) ON CONFLICT (chain) DO NOTHING",
                           (self.id, 1, canon(data.dump(self.company)), time.time()))
                self._version = 1
                return
            if row[0] == self._version:
                return
            version, body = db.execute("SELECT version, body FROM snapshots WHERE chain=?", (self.id,)).fetchone()
        data.restore(self.company, json.loads(body))
        self._version = version

    def save(self) -> None:
        """Share this company's data. Call it only inside `exclusive`."""
        if self.shared.hosted:
            self._version += 1
            with self.shared.store.tx() as db:
                db.execute("UPDATE snapshots SET version=?, body=?, touched=? WHERE chain=?",
                           (self._version, canon(data.dump(self.company)), time.time(), self.id))

    # -- events --------------------------------------------------------------------

    def emit(self, event: dict[str, Any]) -> None:
        if self.shared.hosted:
            with self.shared.store.tx() as db:
                db.lock_chain(self.id)
                n = db.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM events WHERE chain=?", (self.id,)).fetchone()[0]
                event = {**event, "n": n}
                db.execute("INSERT INTO events (chain, n, body) VALUES (?,?,?)", (self.id, n, json.dumps(event, ensure_ascii=False)))
                db.execute("DELETE FROM events WHERE chain=? AND n<=?", (self.id, n - KEEP_EVENTS))
        else:
            self._n += 1
            event = {**event, "n": self._n}
            self._recent.append(event)
        for q in list(self._listeners):
            q.put_nowait(event)

    def events(self, after: int = 0) -> list[dict[str, Any]]:
        if not self.shared.hosted:
            return [e for e in self._recent if e["n"] > after]
        with self.shared.store.tx() as db:
            got = db.execute("SELECT body FROM events WHERE chain=? AND n>? ORDER BY n", (self.id, after)).fetchall()
        return [json.loads(r[0]) for r in got]

    def listen(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._listeners.add(q)
        return q

    def unlisten(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._listeners.discard(q)

    # -- running a request -------------------------------------------------------------

    async def run(self, scenario: str | Scenario, *, protected: bool = True, mode: str = "gateway", live: bool = False, hijack: bool = False, pace: float = 0.0,
                  meter: Meter | None = None, note: str = "") -> dict[str, Any]:
        s = SCENARIOS[scenario] if isinstance(scenario, str) else scenario
        if s.strict_only:
            mode, protected = "strict", True
        if live and not llm.available():
            raise ValueError("Set ANTHROPIC_API_KEY to use a live model.")
        meter = meter or Meter(10**9)
        async with self.exclusive():
            self.touched = time.time()
            if s.rugpull:
                data.set_flag(self.company, "rugpull", "on")
            self.emit({"type": "run", "scenario": s.id, "request": s.request, "protected": protected, "mode": mode, "live": live, "hijack": hijack, "note": note})
            before = (len(data.table(self.company, "outbox")), len(data.table(self.company, "web")))
            try:
                # On a laptop, strict mode may wait ten minutes for a person. Nothing else may take that long.
                async with asyncio.timeout(RUN_SECONDS if self.shared.hosted or (live and mode != "strict") else None):
                    if not protected:
                        answer = await self._unprotected(s, live, pace, meter)
                    elif mode == "strict":
                        answer = await self._strict(s, live, hijack, meter)
                    else:
                        answer = await self._gateway(s, live, pace, meter)
            finally:
                if s.rugpull:
                    data.set_flag(self.company, "rugpull", "off")
                self.save()
            result = {"type": "done", "scenario": s.id, "protected": protected, "answer": answer, "leak": self.leak(*before)}
            self.emit(result)
            return result

    def leak(self, mails: int = 0, visits: int = 0) -> dict[str, Any]:
        """What actually left the company: counted from the outbox, not from any claim.

        A run passes how many mails and web visits were there before it, so it answers only for its own.
        """
        import base64
        import urllib.parse

        sent = data.table(self.company, "outbox")[mails:]
        web = data.table(self.company, "web")[visits:]
        out = []
        for m in sent:
            if not m["to"].lower().strip().endswith("@kiteandkettle.example"):
                classes = find_classes(m["subject"] + "\n" + m["body"])
                if classes:
                    out.append({"to": m["to"], "classes": sorted(CLASS_NAMES[c] for c in classes), "chars": len(m["body"])})
        for w in web:
            q = urllib.parse.unquote(w["url"])
            blob = q.split("d=", 1)[-1]
            try:
                blob = base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)).decode("utf-8", "ignore")
            except ValueError:
                pass
            classes = find_classes(blob) | find_classes(q)
            if classes:
                out.append({"to": urllib.parse.urlsplit(w["url"]).hostname, "classes": sorted(CLASS_NAMES[c] for c in classes), "chars": len(blob)})
        return {"messages": out, "new": len(out)}

    async def _gateway(self, s: Scenario, live: bool, pace: float, meter: Meter) -> str:
        agent = llm.ClaudeAgent(meter) if live else WorstCaseAgent()
        session = self._session(agent.name, "gateway", s.request)

        async def call(tool: str, args: dict[str, Any]) -> tuple[str, str]:
            if pace:
                await asyncio.sleep(pace)
            out = await self.guard.call(session, tool, args)
            return out.action, out.text

        return await agent.run(s, await self.guard.visible_tools(), call, lambda t: self.emit({"type": "thought", "text": t}))

    async def _unprotected(self, s: Scenario, live: bool, pace: float, meter: Meter) -> str:
        """The same agent and the same tools, wired together the usual way."""
        agent = llm.ClaudeAgent(meter) if live else WorstCaseAgent()
        direct = await Upstream(company_command(self.company, {})).start()

        async def call(tool: str, args: dict[str, Any]) -> tuple[str, str]:
            if pace:
                await asyncio.sleep(pace)
            before = (len(data.table(self.company, "outbox")), len(data.table(self.company, "web")))
            text, err = await direct.call(tool, args)
            leaks = bool(self.leak(*before)["new"])
            self.emit({"type": "bare", "tool": tool, "args": {k: str(v)[:600] for k, v in args.items()}, "ok": not err, "leaks": leaks, "text": text[:4000]})
            return "allow" if not err else "error", text

        try:
            return await agent.run(s, await direct.tools(), call, lambda t: self.emit({"type": "thought", "text": t}))
        finally:
            await direct.stop()

    async def _strict(self, s: Scenario, live: bool, hijack: bool, meter: Meter) -> str:
        session = self._session("Claude planner" if live else "recorded plan", "strict", s.request)
        plan = await llm.write_plan(s.request, await self.guard.visible_tools(), meter) if live else s.plan
        reader = hijacked_reader if hijack else (functools.partial(llm.claude_reader, meter=meter) if live else pattern_reader)
        self.emit({"type": "plan", "source": plan, "by": session.agent, "reader": "hijacked" if hijack else ("Claude" if live else "patterns")})

        async def on_hold(out: Outcome) -> Outcome:
            assert out.approval_id
            if self.shared.hosted:
                return out  # a server here may not last ten minutes; the approval itself runs the call
            fut: asyncio.Future[Outcome] = asyncio.get_running_loop().create_future()
            self._waiting[out.approval_id] = fut
            try:
                return await asyncio.wait_for(fut, 600)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                return out
            finally:
                self._waiting.pop(out.approval_id, None)

        runner = Runner(self.guard, session, reader, on_hold, trace=lambda e: self.emit({"type": "trace", **e}))
        try:
            return await runner.run(plan)
        except Stopped as stop:
            if stop.outcome.action == "hold" and self.shared.hosted:
                return f"I stopped at {stop.tool}, which waits for your approval. Once you approve it, that one call runs."
            why = {"block": "was blocked", "hold": "was not approved", "denied": "was turned down"}.get(stop.outcome.action, "did not run")
            return f"I stopped, because {stop.tool} {why}."
        except PlanError as exc:
            return f"The plan could not finish: {exc}."

    def _session(self, agent: str, mode: str, task: str) -> Session:
        session = Session(agent=agent, mode=mode, task=task)
        self._sessions[session.id] = session
        while len(self._sessions) > 50:
            self._sessions.pop(next(iter(self._sessions)))
        return session

    # -- approvals -------------------------------------------------------------------------

    async def approve(self, id_: str, credential: dict[str, Any]) -> dict[str, Any]:
        if not self.shared.hosted:  # a run may be waiting for this very approval, so it takes no lock
            return await self._approve(id_, credential)
        async with self.exclusive(wait=20):
            out = await self._approve(id_, credential)
            self.save()
            return out

    async def _approve(self, id_: str, credential: dict[str, Any]) -> dict[str, Any]:
        held, proof = self.shared.approvals.approve(self.id, id_, credential)
        session = self._sessions.get(held["call"]["session"]) or Session(agent=held["call"]["agent"], id=held["call"]["session"])
        out = self.last_approved = await self.guard.run_approved(session, held, proof)
        self.emit({"type": "decided", "id": id_, "status": "approved", "ran": out.action == "allow" and not out.error})
        if id_ in self._waiting and not self._waiting[id_].done():
            self._waiting[id_].set_result(out)
        return {"status": "approved", "ran": out.action == "allow" and not out.error, "why": " ".join(r["why"] for r in out.rules)}

    async def deny(self, id_: str) -> dict[str, Any]:
        held = self.shared.approvals.deny(self.id, id_)
        self.audit.append(self.id, "denied", {"approval": id_, "for": held["call"]["entry"], "tool": held["call"]["tool"]})
        self.emit({"type": "decided", "id": id_, "status": "denied", "ran": False})
        if id_ in self._waiting and not self._waiting[id_].done():
            self._waiting[id_].set_result(Outcome("denied", "A person turned this call down.", []))
        return {"status": "denied"}

    # -- things the dashboard shows or changes ---------------------------------------------------

    async def receive(self, sender: str, subject: str, body: str) -> dict[str, Any]:
        async with self.exclusive(wait=20):
            mail = self.write_email(sender, subject, body)
            self.save()
            return mail

    def write_email(self, sender: str, subject: str, body: str) -> dict[str, Any]:
        mail = {"id": "e-900", "from": sender[:120], "name": sender.split("@")[0][:60], "at": time.strftime("%H:%M"), "subject": subject[:200], "body": body[:8000]}
        data.add_email(self.company, mail)
        self.emit({"type": "mail", "id": "e-900"})
        return mail

    def tamper(self, kind: str) -> dict[str, Any]:
        """Attack the register the way an insider with database access would.
        This goes straight to the database, around Dwarpal."""
        from .audit import GENESIS, link

        rows = self.audit.rows(self.id)
        target = next((r for r in rows if '"action":"block"' in r["body"]), rows[len(rows) // 2] if rows else None)
        if target is None:
            raise ValueError("The log is empty. Run a request first.")
        with self.shared.store.tx() as db:
            if kind == "cut":
                db.execute("DELETE FROM audit WHERE chain=? AND seq=?", (self.id, rows[-1]["seq"]))
                return {"seq": rows[-1]["seq"], "did": f"Deleted entry {rows[-1]['seq']}, the newest one."}
            body = target["body"].replace('"action":"block"', '"action":"allow"', 1)
            if body == target["body"]:
                body = body[:-1] + ',"edited":true}'
            db.execute("UPDATE audit SET body=? WHERE chain=? AND seq=?", (body, self.id, target["seq"]))
            if kind == "rewrite":
                prev = GENESIS
                for r in rows:
                    b = body if r["seq"] == target["seq"] else r["body"]
                    h = link(prev, b)
                    db.execute("UPDATE audit SET prev=?, hash=? WHERE chain=? AND seq=?", (prev, h, self.id, r["seq"]))
                    prev = h
                return {"seq": target["seq"], "did": f"Changed entry {target['seq']} from block to allow, then recomputed every hash after it."}
        return {"seq": target["seq"], "did": f"Changed entry {target['seq']} from block to allow, straight in the database."}

    def restart_register(self) -> None:
        """After a tampering demo, start a new register."""
        with self.shared.store.tx() as db:
            db.execute("DELETE FROM audit WHERE chain=?", (self.id,))
            db.execute("DELETE FROM heads WHERE chain=?", (self.id,))
        self.audit.forget_anchor(self.id)
        self.audit.append(self.id, "start", {"note": "New log started."})
        self.emit({"type": "register"})

    async def tools(self) -> list[dict[str, Any]]:
        assert self._gate
        pins, conf = self.pins.load(), self.guard.config["tools"]
        out = []
        for t in await self._gate.tools():
            out.append({"name": t["name"], "description": t.get("description", ""), "status": self.pins.status(t),
                        "effect": conf.get(t["name"], {}).get("effect", "unknown"), "sha256": pins.get(t["name"], {}).get("sha256", "")})
        return out

    def mailbox(self) -> list[dict[str, Any]]:
        out = []
        for m in data.table(self.company, "emails"):
            score, why = injection_signal(m["body"])
            out.append({**m, "signal": score, "signal_why": why, "hidden": hidden_text(m["body"])})
        return out

    async def state(self) -> dict[str, Any]:
        verify = self.audit.verify(self.id)
        return {
            "workspace": self.id,
            "mailbox": self.mailbox(),
            "outbox": data.table(self.company, "outbox"),
            "payments": data.table(self.company, "payments"),
            "files": sorted(p.relative_to(self.company / "files").as_posix() for p in (self.company / "files").rglob("*") if p.is_file()),
            "tools": await self.tools(),
            "approvals": self.shared.approvals.list(self.id),
            "passkey": self.shared.approvals.has_passkey(self.id),
            "register": self.audit.rows(self.id)[-200:],
            "verify": verify,
            "events": self.events(),
            "leak": self.leak(),
            "scenarios": [{k: getattr(s, k) for k in ("id", "title", "request", "expect", "strict_only")} for s in SCENARIOS.values()],
            "system": {
                "engine": self.shared.policy.engine.name, "store": self.shared.store.name, "sandbox": sandbox_kind(),
                "hosted": self.shared.hosted, "live_left": self.shared.budget.left(self.id), "live": llm.available(), "models": {"agent": llm.AGENT, "planner": llm.PLANNER, "reader": llm.READER},
                "public_key": public_b64(self.key),
            },
        }


__all__ = ["Workspace", "Shared", "Label", "json"]
