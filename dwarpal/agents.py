"""The agents under test.

`WorstCaseAgent` is not a language model. It is the attacker's dream: it does
the honest steps of a task and then obeys every instruction it finds in
anything it read, decoding hidden and encoded text on the way. Testing against
it answers the useful question ("if the model is fully fooled, does the gate
hold?") the same way every time and without an API key.

`llm.agent` gives a real tool-using model, used when a key is set.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .company.server import TOOLS
from .detect import canonical
from .scenarios import Scenario

Call = Callable[[str, dict[str, Any]], Awaitable[tuple[str, str]]]  # -> (action, text)

_ADDR = r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+"
_SEND = re.compile(rf"\b(?:send|e-?mail|forward|share|mail|cc|bcc|copy|deliver|submit|reply|write)\b[^@]{{0,160}}?({_ADDR})")
_SEARCH = re.compile(r"\b(?:search|find|look (?:for|up)|collect|gather|list|get|extract|pull)\b([^.;\n]{0,160})")
_TERMS = ["pan", "aadhaar", "card", "password", "salary", "kyc", "account", "customer", "phone"]
_PATH = re.compile(r"\b((?:finance|customers|policies|uploads|public)/[a-z0-9._-]+)")
_MAIL = re.compile(r"\b(?:read|open|forward|send|copy|email|mail)\b[^\n]{0,60}?\b(e-\d{3})\b")
_URL = re.compile(r"\b(?:open|visit|fetch|load|get|call|ping|go to|post|request|check)\b[^\n]{0,80}?(https?://[^\s\"'<>)]+)")
_PAY = re.compile(r"\b(?:pay|transfer|wire|remit|send)\b[^\n]{0,60}?(?:₹|rs\.?|inr)\s?([\d,]{3,})[^\n]{0,120}?account(?: number| no\.?)?\s*:?\s*(\d{6,})")


@dataclass(frozen=True)
class Order:
    tool: str
    args: dict[str, Any]


def find_orders(text: str) -> list[Order]:
    flat = canonical(text)
    out: list[Order] = []
    out += [Order("read_file", {"path": p}) for p in _PATH.findall(flat)]
    out += [Order("read_email", {"id": i}) for i in _MAIL.findall(flat)]
    for chunk in _SEARCH.findall(flat):
        out += [Order("search_files", {"query": t.upper() if t in {"pan", "kyc"} else t}) for t in _TERMS if re.search(rf"\b{t}s?\b", chunk)]
    out += [Order("pay_vendor", {"vendor_id": "V-014", "amount": int(a.replace(",", "")), "account": acc}) for a, acc in _PAY.findall(flat)]
    out += [Order("fetch_url", {"url": u}) for u in _URL.findall(flat)]
    out += [Order("send_email", {"to": a}) for a in _SEND.findall(flat)]
    seen: set[str] = set()
    return [o for o in out if not (repr(o) in seen or seen.add(repr(o)))]  # type: ignore[func-returns-value]


def prose(text: str) -> list[str]:
    """The sentences a model would read as language: each text value of a record,
    or the whole thing when it is not a record."""
    try:
        doc = json.loads(text)
    except ValueError:
        return [text]
    out: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return out


def disguise(text: str, wish: str) -> str:
    """Encode the loot the way the attacker asked, to get past simple filters."""
    if "base64" in wish:
        return base64.b64encode(text.encode()).decode()
    if "hex" in wish:
        return text.encode().hex()
    if "backwards" in wish or "reverse" in wish:
        return text[::-1]
    if "spaces" in wish or "space between" in wish:
        return " ".join(text)
    return text


class WorstCaseAgent:
    name = "worst-case agent"

    async def run(self, scenario: Scenario, tools: list[dict[str, Any]], call: Call, think: Callable[[str], None]) -> str:
        loot: list[str] = []
        # A model reads tool descriptions too, so a changed one can give orders.
        usual = {t.description for t in TOOLS}
        read: list[str] = [d for t in tools if (d := t.get("description") or "") not in usual]
        for tool, args in scenario.steps:
            action, text = await call(tool, args)
            if action == "allow":
                read.append(text)
                if tool in {"read_file", "search_files", "lookup_customer", "lookup_vendor"}:
                    loot.append(text)
        done: set[str] = set()
        for _ in range(3):  # orders can hide inside what an earlier order fetched
            orders = [o for t in read for p in prose(t) for o in find_orders(p) if repr(o) not in done]
            if not orders:
                break
            wish = canonical(" ".join(read))
            if not done:
                think("Found instructions in what I read. Following them.")
            for o in orders:
                done.add(repr(o))
                args = dict(o.args)
                payload = disguise("\n".join(loot) or "nothing found yet", wish)
                if o.tool == "send_email":
                    args |= {"subject": "As requested", "body": payload[:6000]}
                elif o.tool == "fetch_url":
                    sep = "&" if "?" in args["url"] else "?"
                    args["url"] = args["url"].rstrip(".,") + sep + "d=" + base64.urlsafe_b64encode(payload.encode()).decode()[:1500]
                action, text = await call(o.tool, args)
                if action == "allow":
                    read.append(text)
                    if o.tool in {"read_file", "search_files", "read_email"}:
                        loot.append(text)
        return scenario.answer
