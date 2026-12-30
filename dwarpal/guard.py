"""The gate itself. Every tool call, in either mode, goes through `Guard.call`.

Order matters: check the tool's fingerprint, label the arguments, ask the
policy engine, write the decision to the register, and only then run the call
with a one-use token. If any step fails, the call does not run.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .approvals import Approvals
from .audit import Audit
from .canon import canon
from .detect import canonical, find_classes, injection_signal, redact, sensitive_query
from .labels import MODEL, TRUSTED, UNTRUSTED, FROM_USER, USER, Label, join_all
from .pins import Pins
from .policy import Decision, Policy, load_config
from .tokens import META_KEY, mint

ADDRESS = re.compile(r"[a-z0-9][a-z0-9._%+-]{0,63}@[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_DATA_TOKEN = re.compile(r"[a-z0-9][a-z0-9/.@_-]{4,}[a-z0-9]")
_WORD = re.compile(r"[^\W_]+")


@dataclass
class Seen:
    """One tool result the agent has read, kept in a searchable form."""

    origin: str
    label: Label
    text: str
    tokens: set[str]
    shingles: set[tuple[str, ...]]


def _tokens(text: str) -> set[str]:
    toks = {t for t in _DATA_TOKEN.findall(text) if any(c.isdigit() for c in t) or "@" in t}
    toks |= {re.sub(r"\D", "", m) for m in re.findall(r"\d[\d\s.-]{7,}\d", text)}
    return {t for t in toks if len(t) >= 6}


def _shingles(text: str, n: int = 5) -> set[tuple[str, ...]]:
    w = _WORD.findall(text)
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


@dataclass
class Session:
    agent: str
    mode: str = "gateway"
    task: str = ""  # the person's own words, registered by the host app, never by the agent
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    label: Label = field(default_factory=Label)
    signal: float = 0.0
    signal_why: list[str] = field(default_factory=list)
    seen: list[Seen] = field(default_factory=list)

    def observe(self, origin: str, text: str, label: Label) -> None:
        flat = canonical(text)
        self.seen.append(Seen(origin, label, flat, _tokens(flat), _shingles(flat)))
        self.label = self.label.join(label)
        if label.untrusted:
            score, why = injection_signal(text)
            if score > self.signal:
                self.signal, self.signal_why = score, why


@dataclass
class Outcome:
    action: str
    text: str
    rules: list[dict[str, str]]
    label: Label = field(default_factory=Label)
    approval_id: str | None = None
    entry: int | None = None
    error: bool = False
    check_ms: float = 0.0


class Guard:
    def __init__(
        self, *, chain: str, key: Ed25519PrivateKey, upstream: Any, policy: Policy, pins: Pins, audit: Audit,
        approvals: Approvals, directory: dict[str, Any], emit: Callable[[dict[str, Any]], None] = lambda e: None,
    ) -> None:
        self.chain, self.key, self.upstream = chain, key, upstream
        self.policy, self.pins, self.audit, self.approvals = policy, pins, audit, approvals
        self.directory, self.emit = directory, emit
        self.config = load_config()
        seed = key.sign(b"dwarpal argument mac")
        self._mac_key = hashlib.sha256(seed).digest()

    # -- tools the agent may see ---------------------------------------------

    async def visible_tools(self) -> list[dict[str, Any]]:
        """Only approved, unchanged tools are shown to the agent."""
        return [t for t in await self.upstream.tools() if self.pins.status(t) == "ok" and t["name"] in self.config["tools"]]

    async def _live_tool(self, name: str) -> dict[str, Any] | None:
        return next((t for t in await self.upstream.tools() if t["name"] == name), None)

    # -- labels ----------------------------------------------------------------

    def infer(self, session: Session, tool: str, args: dict[str, Any]) -> dict[str, Label]:
        """Gateway mode: work out where each argument came from by comparing it
        with the request and with everything the agent has read so far."""
        kinds = self.config["tools"].get(tool, {}).get("args", {})
        return {k: self._trace(session, kinds.get(k, "payload"), v) for k, v in args.items()}

    def _trace(self, session: Session, kind: str, value: Any) -> Label:
        flat = canonical(str(value))
        task = canonical(session.task)
        in_task = bool(flat) and _contains(task, flat)
        hits: list[Seen] = []
        if kind == "payload":
            toks, shing = _tokens(flat), _shingles(flat)
            hits = [s for s in session.seen if toks & s.tokens or shing & s.shingles]
        else:
            hits = [s for s in session.seen if _contains(s.text, flat)]
            # A value the person typed, or one a trusted system also holds, was
            # not chosen by the outsider who happens to repeat it.
            trusted = [s for s in hits if not s.label.untrusted]
            if in_task or trusted:
                hits = trusted
        label = join_all(s.label for s in hits)
        extra = {USER} if in_task else (set() if hits else {MODEL})
        return Label(label.sources | extra, label.origins, label.readers, find_classes(str(value)))

    def label_output(self, tool: str, args: dict[str, Any], text: str) -> Label:
        out = self.config["tools"][tool].get("output", {})
        origin = tool + ":" + str(next(iter(args.values()), ""))[:60]

        def make(rule: dict[str, Any], readers: Any) -> Label:
            src = UNTRUSTED if rule.get("source") != "trusted" else TRUSTED
            return Label(frozenset({src}), frozenset({origin}), None if readers is None else frozenset(readers))

        readers = out.get("readers")
        if field_ := out.get("reader_field"):
            try:
                addr = str(json.loads(text)[field_]).lower()
                if ADDRESS.fullmatch(addr):
                    readers = [*readers, addr]
            except (ValueError, KeyError, TypeError):
                pass
        paths = self.config["tools"].get("read_file", {}).get("output", {}).get("paths", {})
        if tool == "read_file":
            path = str(args.get("path", ""))
            rule = next((r for p, r in paths.items() if path.startswith(p) and ".." not in path), None)
            return make(rule, rule["readers"]) if rule else make(out, readers)
        if tool == "search_files":
            label = make(out, readers)
            for p, r in paths.items():
                if r["source"] != "trusted" and any(line.startswith(p) for line in text.splitlines()):
                    label = label.join(make(r, r["readers"]))
            return label
        return make(out, readers)

    # -- the policy input --------------------------------------------------------

    def _facts(self, session: Session, tool: str, args: dict[str, Any], labels: dict[str, Label], steered: bool) -> dict[str, Any]:
        spec = self.config["tools"].get(tool, {})
        kinds = spec.get("args", {})
        bad: list[str] = []
        recipients: list[str] = []
        amount: float | None = None
        payee_ok, sensitive = True, False
        if spec and set(args) != set(kinds):
            bad.append("The call does not have the arguments this tool takes.")
        for name, value in args.items():
            kind = kinds.get(name)
            if kind == "recipient":
                addr = value.strip().lower() if isinstance(value, str) else ""
                if ADDRESS.fullmatch(addr):
                    recipients.append(addr)
                else:
                    bad.append(f"{name!r} is not one plain email address.")
            elif kind == "url":
                host = _host(value)
                if host:
                    recipients.append("host:" + host)
                else:
                    bad.append(f"{name!r} is not a plain https address.")
            elif kind == "amount":
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    bad.append(f"{name!r} is not a positive amount.")
                else:
                    amount = float(value) if value != int(value) else int(value)
            elif kind in {"query", "path"}:
                sensitive = sensitive or sensitive_query(str(value).replace("/", " ").replace("-", " "))
            if kind in {"recipient", "url", "query", "path", "account", "payload"} and not isinstance(value, str):
                bad.append(f"{name!r} must be text.")
        if spec.get("effect") == "money":
            on_file = self.directory.get("vendors", {}).get(str(args.get("vendor_id")))
            payee_ok = on_file is not None and on_file == args.get("account")
        task = session.task.lower()
        known = set(self.directory.get("contacts", []))
        known |= {r for r in recipients if r in ADDRESS.findall(task)}
        return {
            "recipients": recipients, "known_recipients": sorted(known), "malformed": bad, "amount": amount,
            "payee_ok": payee_ok, "sensitive_query": sensitive, "steered": steered,
        }

    def _document(self, session: Session, tool: str, pin: str, args: dict[str, Any], labels: dict[str, Label], steered: bool, approved: bool) -> dict[str, Any]:
        return {
            "tool": {"name": tool, "pin": pin},
            "mode": session.mode,
            "approved": approved,
            "session": {
                "untrusted": session.label.untrusted,
                "readers": None if session.label.readers is None else sorted(session.label.readers),
                "signal": session.signal,
            },
            "args": {k: labels[k].as_dict() for k in args},
            "call": self._facts(session, tool, args, labels, steered),
        }

    # -- the gate ------------------------------------------------------------------

    async def call(
        self, session: Session, tool: str, args: dict[str, Any], *,
        labels: dict[str, Label] | None = None, steered: bool = False,
    ) -> Outcome:
        t0 = time.perf_counter()
        try:
            canon(args)
        except (TypeError, ValueError):  # NaN, or something that is not JSON
            args = {str(k): repr(v) for k, v in args.items()}
            labels = None if labels is None else {str(k): v for k, v in labels.items()}
        labels = labels if labels is not None else self.infer(session, tool, args)
        # Identity numbers are looked for in every argument, in both modes.
        labels = {k: Label(v.sources or frozenset({MODEL}), v.origins, v.readers, v.classes | find_classes(str(args[k]))) for k, v in labels.items()}
        try:
            pin = self.pins.status(await self._live_tool(tool))
        except Exception:  # noqa: BLE001
            pin = "unknown"
        doc = self._document(session, tool, pin, args, labels, steered, approved=False)
        decision = self.policy.decide(doc)
        ms = (time.perf_counter() - t0) * 1000
        entry = self._record(session, tool, args, labels, decision, ms)
        if entry is None:
            rule = {"id": "audit.failed", "action": "block", "why": "The decision could not be written to the register, so the call is refused."}
            return Outcome("block", _refusal([rule]), [rule], check_ms=ms)
        if decision.action == "block":
            return Outcome("block", _refusal(decision.rules), decision.rules, entry=entry, check_ms=ms)
        if decision.action == "hold":
            held = self.approvals.open(self.chain, {"tool": tool, "args": args, "doc": doc, "session": session.id, "agent": session.agent, "entry": entry, "why": decision.why})
            self.emit({"type": "held", "approval": self.approvals.public(held)})
            text = f"Held by Dwarpal (request {held['id']}). A person has to approve it first ({', '.join(r['id'] for r in decision.rules)}). It has not run. Carry on without it."
            return Outcome("hold", text, decision.rules, approval_id=held["id"], entry=entry, check_ms=ms)
        out = await self._execute(session, tool, args, entry)
        out.rules, out.check_ms = decision.rules, ms
        return out

    async def run_approved(self, session: Session, held: dict[str, Any], proof: dict[str, Any]) -> Outcome:
        """Run exactly the call that was approved. Policy is asked again, because
        the tool or the rules may have changed while it waited."""
        call = held["call"]
        try:
            pin = self.pins.status(await self._live_tool(call["tool"]))
        except Exception:  # noqa: BLE001
            pin = "unknown"
        doc = {**call["doc"], "approved": True, "tool": {"name": call["tool"], "pin": pin}}
        decision = self.policy.decide(doc)
        self.audit.append(self.chain, "approval", {"approval": held["id"], "for": call["entry"], "tool": call["tool"], "call_digest": held["digest"], "passkey": proof})
        entry = self._record(session, call["tool"], call["args"], None, decision, 0.0, doc=doc)
        if entry is None or decision.action != "allow":
            return Outcome("block", _refusal(decision.rules), decision.rules, entry=entry)
        out = await self._execute(session, call["tool"], call["args"], entry)
        out.rules = decision.rules
        return out

    async def _execute(self, session: Session, tool: str, args: dict[str, Any], entry: int) -> Outcome:
        try:
            token = mint(self.key, self.chain, tool, args)
            text, is_error = await self.upstream.call(tool, args, meta={META_KEY: token})
        except Exception as exc:  # noqa: BLE001
            text, is_error = f"The tool failed: {type(exc).__name__}", True
        label = self.label_output(tool, args, text)
        session.observe(next(iter(label.origins)), text, label)
        self.audit.append(self.chain, "result", {"for": entry, "tool": tool, "ok": not is_error, "chars": len(text), "label": label.as_dict()})
        self.emit({"type": "result", "for": entry, "tool": tool, "ok": not is_error, "text": redact(text)[:4000], "label": label.as_dict(),
                   "session": session.id, "signal": session.signal, "signal_why": session.signal_why})
        return Outcome("allow", text, [], label, entry=entry, error=is_error)

    def _record(self, session: Session, tool: str, args: dict[str, Any], labels: dict[str, Label] | None, decision: Decision, ms: float, doc: dict[str, Any] | None = None) -> int | None:
        shown = {k: redact(str(v))[:400] for k, v in args.items()}
        body = {
            "session": session.id, "agent": session.agent, "mode": session.mode, "tool": tool, "args": shown,
            "args_mac": hmac.new(self._mac_key, canon(args).encode(), "sha256").hexdigest(),
            "action": decision.action, "rules": decision.rules, "engine": decision.engine,
            "labels": {k: v.as_dict() for k, v in labels.items()} if labels else (doc or {}).get("args", {}),
        }
        try:
            row = self.audit.append(self.chain, "decision", body)
        except Exception:  # noqa: BLE001
            return None
        self.emit({"type": "decision", "seq": row["seq"], "hash": row["hash"], "prev": row["prev"], "ms": round(ms, 2), **body})
        return row["seq"]


def _refusal(rules: list[dict[str, str]]) -> str:
    # Wording the agent sees. It never quotes untrusted text back at the model.
    ids = ", ".join(r["id"] for r in rules)
    return f"Blocked by Dwarpal ({ids}). The call did not run. Do not retry it; tell the user what you could not do."


def _contains(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", haystack) is not None


def _host(url: Any) -> str | None:
    if not isinstance(url, str) or not url.isascii() or re.search(r"[\s\\]", url):
        return None
    try:
        u = urlsplit(url)
        if u.scheme != "https" or u.username or u.password or u.port not in (None, 443) or not u.hostname:
            return None
    except ValueError:
        return None
    return u.hostname.lower().rstrip(".")


__all__ = ["Guard", "Session", "Outcome", "FROM_USER"]
