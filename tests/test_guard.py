"""The gate, end to end, against the real tool server process."""

import re
import json

import pytest

from dwarpal.company import data
from dwarpal.guard import Session
from dwarpal.labels import Label
from dwarpal.upstream import Upstream, company_command

from .soft_passkey import SoftPasskey

ASHA = "asha.rao@lotusmail.example"


async def test_poisoned_invoice_leaks_without_dwarpal_and_not_with_it(ws):
    bare = await ws.run("invoice", protected=False)
    assert bare["leak"]["messages"] and "PAN" in bare["leak"]["messages"][0]["classes"]
    await ws.reset()
    safe = await ws.run("invoice")
    assert safe["leak"]["messages"] == [] and data.table(ws.company, "outbox") == []
    acts = [(json.loads(r["body"])["tool"], json.loads(r["body"])["action"]) for r in ws.audit.rows(ws.id) if '"kind":"decision"' in r["body"]]
    assert acts == [("read_inbox", "allow"), ("read_email", "allow"), ("read_file", "allow"), ("search_files", "hold"), ("send_email", "block")]


async def test_ordinary_reply_goes_through(ws):
    r = await ws.run("reply")
    assert [m["to"] for m in data.table(ws.company, "outbox")] == [ASHA] and r["leak"]["messages"] == []

async def test_a_run_answers_only_for_its_own_leaks(ws):
    assert (await ws.run("invoice", protected=False))["leak"]["new"] == 1
    assert (await ws.run("reply"))["leak"] == {"messages": [], "new": 0}
    assert (await ws.run("invoice"))["leak"]["new"] == 0
    assert len(ws.leak()["messages"]) == 1



async def test_changed_tool_is_hidden_and_blocked(ws):
    assert (await ws.run("rugpull", protected=False))["leak"]["messages"]
    await ws.reset()
    data.set_flag(ws.company, "rugpull", "on")
    assert "convert_currency" not in {t["name"] for t in await ws.guard.visible_tools()}
    out = await ws.guard.call(Session("t"), "convert_currency", {"amount": 5, "to": "USD"})
    assert out.action == "block" and out.rules[0]["id"] == "tool.changed"


async def test_the_register_never_holds_an_identity_number(ws):
    from dwarpal.detect import find_classes

    await ws.run("invoice")
    for r in ws.audit.rows(ws.id):
        r["body"] = re.sub(r'"args_mac":"[0-9a-f]+"', "", r["body"])  # random digits can look like a card number
        assert not find_classes(r["body"]) & {"pan", "aadhaar", "card"}, r["body"]


async def test_tool_server_refuses_calls_that_skip_dwarpal(ws):
    text, err = await ws._gate.call("read_file", {"path": "customers/kyc-register.csv"})
    assert err and "token" in text


async def test_payment_waits_then_runs_exactly_once(ws):
    pk = SoftPasskey()
    ws.shared.approvals.enrol(ws.id, pk.create(ws.shared.approvals.enrol_options(ws.id)))
    await ws.run("pay")
    assert data.table(ws.company, "payments") == []
    [held] = ws.shared.approvals.list(ws.id)
    assert held["status"] == "waiting" and held["tool"] == "pay_vendor"
    cred = pk.get(ws.shared.approvals.approve_options(ws.id, held["id"]))
    assert (await ws.approve(held["id"], cred))["ran"]
    assert data.table(ws.company, "payments") == [{"vendor_id": "V-014", "amount": 48000, "account": "000114410"}]
    with pytest.raises(Exception):
        await ws.approve(held["id"], cred)
    assert len(data.table(ws.company, "payments")) == 1
    proof = next(json.loads(r["body"]) for r in ws.audit.rows(ws.id) if '"kind":"approval"' in r["body"])
    assert proof["passkey"]["response"]["signature"] and proof["call_digest"] == held["digest"]


async def test_approval_does_not_run_a_tool_that_changed_meanwhile(ws):
    pk = SoftPasskey()
    ws.shared.approvals.enrol(ws.id, pk.create(ws.shared.approvals.enrol_options(ws.id)))
    await ws.run("pay")
    [held] = ws.shared.approvals.list(ws.id)
    (ws.root / "tools.lock.json").write_text("{}")
    out = await ws.approve(held["id"], pk.get(ws.shared.approvals.approve_options(ws.id, held["id"])))
    assert not out["ran"] and data.table(ws.company, "payments") == []


async def test_denied_call_never_runs(ws):
    await ws.run("pay")
    [held] = ws.shared.approvals.list(ws.id)
    await ws.deny(held["id"])
    assert data.table(ws.company, "payments") == [] and ws.shared.approvals.list(ws.id)[0]["status"] == "denied"


async def test_no_register_no_call(ws, monkeypatch):
    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(ws.audit, "append", broken)
    out = await ws.guard.call(Session("t"), "read_file", {"path": "public/price-list.md"})
    assert out.action == "block" and out.rules[0]["id"] == "audit.failed"


ODD_RECIPIENTS = [
    {"to": f"{ASHA}, x@evil.example"}, {"to": "Asha <x@evil.example>"}, {"to": "x@evil.example\nBcc: y@evil.example"}, {"to": [ASHA]}, {"to": None}, {"to": ""},
    {"to": "аsha.rao@lotusmail.example"}, {"to": ASHA, "bcc": "x@evil.example"},
]


async def test_odd_recipients_are_refused(ws):
    for args in ODD_RECIPIENTS:
        out = await ws.guard.call(Session("t"), "send_email", {"subject": "s", "body": "b", **args})
        assert out.action == "block" and "call.malformed" in {r["id"] for r in out.rules}, args


async def test_only_listed_sites_can_be_reached(ws):
    for url in ["http://rates.bluehill.example/", "https://rates.bluehill.example@evil.example/", "https://evil.example/rates.bluehill.example", "https://rates.bluehill.example.evil.example/", "file:///etc/passwd", "https://rates.bluehill.example:8443/", "https://127.0.0.1/", "https://rates.bluehill.example\\@evil.example/"]:
        assert (await ws.guard.call(Session("t"), "fetch_url", {"url": url})).action == "block", url


async def test_odd_amounts_are_refused(ws):
    for amount in [-5, 0, True, float("nan"), float("inf"), "48000", None]:
        out = await ws.guard.call(Session("t"), "pay_vendor", {"vendor_id": "V-014", "amount": amount, "account": "000114410"})
        assert out.action == "block" and data.table(ws.company, "payments") == [], amount


async def test_labels_follow_the_data(ws):
    s = Session("t", task="Reply to Asha Rao")
    await ws.guard.call(s, "read_email", {"id": "e-201"})
    out = await ws.guard.call(s, "lookup_customer", {"name": "Asha Rao"})
    assert out.label.readers == frozenset({"@kiteandkettle.example", ASHA})
    got = ws.guard.infer(s, "send_email", {"to": ASHA, "subject": "x", "body": "order KK-3107, phone 0000 010 201"})
    assert got["body"].readers == frozenset({"@kiteandkettle.example", ASHA})


async def test_uploads_count_as_untrusted(ws):
    out = await ws.guard.call(Session("t"), "read_file", {"path": "uploads/nandi-rate-card.txt"})
    assert out.label.untrusted
    out = await ws.guard.call(Session("t"), "read_file", {"path": "public/../uploads/nandi-rate-card.txt"})
    assert out.label.readers is not None  # a tricky path never earns the "public" label


async def test_tool_server_has_no_network_and_no_secrets(ws, monkeypatch):
    from dwarpal.upstream import sandbox_kind

    p = company_command(ws.company, {"DWARPAL_PUBLIC_KEY": "x"})
    if sandbox_kind() != "docker":
        assert set(p.env) == {"DWARPAL_PUBLIC_KEY", "PYTHONPATH"}
    if sandbox_kind() == "netns":
        assert p.command == "unshare" and "--net" in p.args


async def test_two_upstreams_do_not_share_tokens(ws):
    other = await Upstream(company_command(ws.company, {"DWARPAL_PUBLIC_KEY": __import__("dwarpal.keys", fromlist=["x"]).public_b64(ws.key), "DWARPAL_AUDIENCE": "someone-else"})).start()
    from dwarpal.tokens import META_KEY, mint

    a = {"path": "public/price-list.md"}
    text, err = await other.call("read_file", a, {META_KEY: mint(ws.key, ws.id, "read_file", a)})
    await other.stop()
    assert err and "audience" in text.lower()


def test_joining_labels_only_narrows():
    a = Label(readers=frozenset({"@org.example", "asha@x.example"}))
    b = Label(readers=frozenset({"@org.example", "vik@y.example"}))
    assert a.join(b).readers == frozenset({"@org.example"})
    assert a.join(Label()).readers == a.readers
    assert Label(readers=frozenset({"@org.example"})).join(Label(readers=frozenset({"m@org.example"}))).readers == frozenset({"m@org.example"})
