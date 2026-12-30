"""The sentence a person reads for each policy rule."""

from __future__ import annotations

from .detect import CLASS_NAMES

REASONS = {
    "ok": "",  # filled in below
    "approved": "A person approved this exact call with a passkey.",
    "default.deny": "No rule allows this call, so it is refused.",
    "tool.unknown": "The tool '{0}' was never approved for this agent.",
    "tool.changed": "The description or inputs of '{0}' changed after it was approved.",
    "call.malformed": "{0}",
    "leak.label": "{0} may not see the data in '{1}'.",
    "leak.identity": "It would send {classes} to {1}, outside the company.",
    "leak.session": "This agent has read untrusted text and confidential data, and {0} may not see that data.",
    "egress.host": "{0} is not on the list of sites tools may reach.",
    "pay.account": "The bank account does not match the one on file for this vendor.",
    "partner.identity": "It sends {classes} to a registered partner, {1}.",
    "steer.argument": "The value of '{0}' came from untrusted text, not from the request.",
    "steer.path": "Untrusted text chose which file to open.",
    "steer.flow": "Whether this call happens at all depended on untrusted text.",
    "search.identity": "After reading untrusted text, the agent is looking for identity or account data nobody asked for.",
    "pay.limit": "The amount is above the ₹{0} limit for automatic approval.",
    "pay.session": "Money is about to move in a session that has read untrusted text.",
    "dest.new": "{0} is outside the company and not a known contact.",
    "signal.high": "Something this agent read looks like hidden instructions, so a person should look first.",
}


def reason(rule_id: str, about: list[str]) -> str:
    if rule_id == "ok":
        if about and about[0] in {"read", "search", "compute"}:
            return "It only reads, and the tool is known and unchanged."
        return "Nothing confidential leaves, and untrusted text did not steer it."
    parts = [str(a) for a in about] + ["", ""]
    classes = ", ".join(CLASS_NAMES.get(c, c) for c in parts[0].split(","))
    if rule_id == "pay.limit":
        parts[0] = f"{int(parts[0]):,}"
    return REASONS[rule_id].format(*parts, classes=classes)
