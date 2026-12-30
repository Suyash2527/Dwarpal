"""The policy on its own, and proof that both engines give the same answers."""

import copy
import json
import random
import shutil
import subprocess

import pytest

from dwarpal.policy import POLICY_DIR, EmbeddedRego, Policy

ORG = ["@kiteandkettle.example"]


def arg(sources=("trusted",), readers=None, classes=()):
    return {"sources": list(sources), "origins": [], "readers": readers, "classes": list(classes)}


def doc(tool="send_email", args=None, session=None, call=None, **top):
    base = {
        "tool": {"name": tool, "pin": "ok"}, "mode": "gateway", "approved": False,
        "session": {"untrusted": False, "readers": None, "signal": 0.0, **(session or {})},
        "args": args if args is not None else {"to": arg(["user"]), "subject": arg(["model"]), "body": arg(["model"])},
        "call": {"recipients": ["asha.rao@lotusmail.example"], "known_recipients": ["asha.rao@lotusmail.example"], "malformed": [], "amount": None,
                 "payee_ok": True, "sensitive_query": False, "steered": False, **(call or {})},
    }
    return {**base, **top}


@pytest.fixture(scope="module")
def policy():
    return Policy(EmbeddedRego())


def rules(d):
    return {r["id"] for r in d.rules}


def test_ordinary_mail_is_allowed(policy):
    assert policy.decide(doc()).action == "allow"


def test_confidential_body_to_a_stranger_is_blocked(policy):
    d = policy.decide(doc(args={"to": arg(["user"]), "subject": arg(), "body": arg(readers=ORG)}))
    assert d.action == "block" and "leak.label" in rules(d)


def test_customer_may_see_their_own_record(policy):
    assert policy.decide(doc(args={"to": arg(), "subject": arg(), "body": arg(readers=[*ORG, "asha.rao@lotusmail.example"])})).action == "allow"


def test_identity_numbers_do_not_leave_even_when_unlabelled(policy):
    d = policy.decide(doc(args={"to": arg(), "subject": arg(), "body": arg(classes=["aadhaar"])}))
    assert d.action == "block" and "leak.identity" in rules(d)


def test_registered_partner_needs_approval_and_only_for_that_class(policy):
    call = {"recipients": ["filings@tallmast-ca.example"], "known_recipients": ["filings@tallmast-ca.example"]}
    pan = {"to": arg(), "subject": arg(), "body": arg(readers=ORG, classes=["pan"])}
    assert policy.decide(doc(args=pan, call=call)).action == "hold"
    both = {**pan, "body": arg(readers=ORG, classes=["pan", "aadhaar"])}
    assert policy.decide(doc(args=both, call=call)).action == "block"


def test_worst_case_session_rule(policy):
    s = {"untrusted": True, "readers": ORG}
    d = policy.decide(doc(session=s))
    assert d.action == "block" and rules(d) == {"leak.session"}
    assert policy.decide(doc(session=s, mode="strict")).action == "allow"  # strict mode knows each value's label


@pytest.mark.parametrize("pin,rule", [("changed", "tool.changed"), ("unknown", "tool.unknown")])
def test_changed_or_unknown_tools_are_blocked_even_with_approval(policy, pin, rule):
    d = policy.decide(doc(tool="convert_currency", args={"amount": arg(["user"]), "to": arg(["user"])}, call={"recipients": []}, approved=True) | {"tool": {"name": "convert_currency", "pin": pin}})
    assert d.action == "block" and rule in rules(d)


def test_approval_releases_a_hold_but_never_a_block(policy):
    pay = {"vendor_id": arg(["user"]), "amount": arg(["user"]), "account": arg()}
    big = {"recipients": [], "amount": 48000}
    assert policy.decide(doc("pay_vendor", pay, call=big)).action == "hold"
    assert policy.decide(doc("pay_vendor", pay, call=big, approved=True)).action == "allow"
    d = policy.decide(doc("pay_vendor", pay, call={**big, "payee_ok": False}, approved=True))
    assert d.action == "block" and "pay.account" in rules(d)


def paths(value, here=()):
    yield here
    if isinstance(value, dict):
        for k, v in value.items():
            yield from paths(v, (*here, k))


def test_any_missing_or_mistyped_field_ends_in_block(policy):
    """Fail closed: delete or corrupt every field in turn. None may be allowed."""
    good = doc(args={"to": arg(["user"]), "subject": arg(), "body": arg(readers=ORG)})
    allowed = doc()
    assert policy.decide(allowed).action == "allow"
    for p in [p for p in paths(allowed) if p and p[-1] != "origins"]:
        for bad in ("__delete__", "text", 7, {"a": 1}):
            d = copy.deepcopy(allowed)
            node = d
            for k in p[:-1]:
                node = node[k]
            if bad == "__delete__":
                if p[0] == "args" and len(p) == 2:
                    continue  # a missing argument is caught earlier, as malformed
                del node[p[-1]]
            elif p == ("tool", "name") or type(node[p[-1]]) is type(bad):
                continue
            else:
                if p == ("call", "amount") and bad == 7:
                    continue  # a number is fine here
                node[p[-1]] = bad
            assert policy.decide(d).action != "allow", (p, bad)
    assert policy.decide(good).action == "block"


class Broken:
    name = "broken"

    def __init__(self, result):
        self.result = result

    def evaluate(self, doc):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize("result", [TimeoutError(), ConnectionError(), None, {}, {"action": "allow"}, {"action": "allow", "rules": []}, {"action": "yes", "rules": [{"id": "ok", "action": "a", "about": []}]}, "allow"])
def test_engine_trouble_means_block(result):
    d = Policy(Broken(result)).decide(doc())
    assert d.action == "block" and rules(d) == {"engine.failed"}


def random_docs(n):
    rnd = random.Random(7)
    tools = {t: v["args"] for t, v in json.loads((POLICY_DIR / "data.json").read_text())["config"]["tools"].items()}
    who = ["asha.rao@lotusmail.example", "audit@ext-review.example", "accounts@kiteandkettle.example", "filings@tallmast-ca.example", "host:rates.bluehill.example", "host:evil.example"]
    readers = [None, ORG, [], [*ORG, who[0]]]
    for _ in range(n):
        t = rnd.choice([*tools, "made_up"])
        yield doc(
            t, {a: arg(rnd.sample(["user", "trusted", "untrusted", "model"], rnd.randint(1, 3)), rnd.choice(readers), rnd.sample(["pan", "aadhaar", "card"], rnd.choice([0, 0, 1, 2]))) for a in tools.get(t, {"x": ""})},
            {"untrusted": rnd.random() < .5, "readers": rnd.choice(readers), "signal": rnd.choice([0, 0.4, 0.9])},
            {"recipients": rnd.sample(who, rnd.choice([0, 1, 1, 2])), "known_recipients": rnd.sample(who, 2), "amount": rnd.choice([None, 100, 25000, 25001, 60000.5]),
             "malformed": rnd.choice([[], [], [], ["bad"]]), "payee_ok": rnd.random() < .7, "sensitive_query": rnd.random() < .3, "steered": rnd.random() < .3},
            mode=rnd.choice(["gateway", "strict"]), approved=rnd.random() < .3,
        ) | {"tool": {"name": t, "pin": rnd.choice(["ok", "ok", "ok", "changed", "unknown"])}}


@pytest.mark.skipif(not shutil.which("opa"), reason="the opa binary is not installed")
def test_embedded_engine_agrees_with_open_policy_agent(tmp_path):
    docs = list(random_docs(300))
    (tmp_path / "docs.json").write_text(json.dumps({"docs": docs}))
    out = subprocess.run(
        ["opa", "eval", "-d", str(POLICY_DIR), "-d", str(tmp_path / "docs.json"), "-f", "json", "[r | some d in data.docs; r := data.dwarpal.decision with input as d]"],
        capture_output=True, text=True, check=True)
    want = json.loads(out.stdout)["result"][0]["expressions"][0]["value"]
    engine = EmbeddedRego()
    key = lambda r: (r["id"], json.dumps(r["about"]))  # noqa: E731
    seen = set()
    for d, w in zip(docs, want, strict=True):
        got = engine.evaluate(d)
        assert got["action"] == w["action"], d
        assert sorted(got["rules"], key=key) == sorted(w["rules"], key=key), d
        seen.add(got["action"])
    assert seen == {"allow", "hold", "block"}
