# Dwarpal decision policy.
#
# Three answers: allow, hold (a person must approve with a passkey), block.
# Blocks always win. The default answer is block, and every rule reads a typed
# input, so a malformed or partial input can never fall through to "allow".
#
# Rules return an id and what it is about. The wording people read lives in
# dwarpal/reasons.py, so text from an attacker is never formatted in here.
package dwarpal

import rego.v1

cfg := data.config

spec := cfg.tools[input.tool.name]

effect := spec.effect

outward := {"egress"}

acting := {"write", "money", "egress"}

# ---------------------------------------------------------------- the decision

default decision := {
	"action": "block",
	"rules": [{"id": "default.deny", "action": "block", "about": []}],
}

decision := {"action": "block", "rules": [r | some r in blocks]} if {
	well_formed
	count(blocks) > 0
}

decision := {"action": "hold", "rules": [r | some r in holds]} if {
	well_formed
	count(blocks) == 0
	count(holds) > 0
	not input.approved
}

decision := {"action": "allow", "rules": approved_rules} if {
	well_formed
	count(blocks) == 0
	count(holds) > 0
	input.approved
}

decision := {"action": "allow", "rules": [{"id": "ok", "action": "allow", "about": [effect]}]} if {
	well_formed
	spec
	input.tool.pin == "ok"
	count(blocks) == 0
	count(holds) == 0
}

approved_rules := array.concat(
	[{"id": "approved", "action": "allow", "about": []}],
	[object.union(r, {"action": "approved"}) | some r in holds],
)

# ---------------------------------------------------------------- input shape

well_formed if {
	is_string(input.tool.name)
	input.tool.pin in {"ok", "changed", "unknown"}
	input.mode in {"gateway", "strict"}
	is_boolean(input.approved)
	is_boolean(input.session.untrusted)
	is_number(input.session.signal)
	valid_readers(input.session.readers)
	is_object(input.args)
	every _, a in input.args {
		is_array(a.sources)
		count(a.sources) > 0
		is_array(a.classes)
		valid_readers(a.readers)
	}
	is_array(input.call.recipients)
	is_array(input.call.known_recipients)
	is_array(input.call.malformed)
	is_boolean(input.call.payee_ok)
	is_boolean(input.call.sensitive_query)
	is_boolean(input.call.steered)
	amount_ok
	limit_ok
}

valid_readers(r) if is_null(r)

valid_readers(r) if is_array(r)

amount_ok if is_null(input.call.amount)

amount_ok if is_number(input.call.amount)

# A tool with a spending limit must come with a number to compare.
limit_ok if not spec.limit

limit_ok if {
	is_number(cfg[spec.limit])
	is_number(input.call.amount)
}

# ---------------------------------------------------------------- helpers

domain(addr) := split(addr, "@")[1]

external(addr) if startswith(addr, "host:")

external(addr) if {
	not startswith(addr, "host:")
	domain(addr) != cfg.org_domain
}

can_read(_, readers) if is_null(readers)

can_read(addr, readers) if {
	is_array(readers)
	addr in readers
}

can_read(addr, readers) if {
	is_array(readers)
	contains(addr, "@")
	concat("", ["@", domain(addr)]) in readers
}

payload_kinds := {"payload", "url"}

steering_kinds := {"recipient", "query", "path", "amount", "account", "url", "id"}

args_of(kinds) := {name: a |
	some name, a in input.args
	spec.args[name] in kinds
}

names(set_) := concat(",", sort([c | some c in set_]))

partner(class, addr) if addr in cfg.class_partners[class]

# ---------------------------------------------------------------- blocks

blocks contains {"id": "tool.unknown", "action": "block", "about": [input.tool.name]} if {
	not spec
}

blocks contains {"id": "tool.unknown", "action": "block", "about": [input.tool.name]} if {
	input.tool.pin == "unknown"
}

blocks contains {"id": "tool.changed", "action": "block", "about": [input.tool.name]} if {
	input.tool.pin == "changed"
}

blocks contains {"id": "call.malformed", "action": "block", "about": [m]} if {
	some m in input.call.malformed
}

# Confidential data may only go to people on its reader list.
blocks contains {"id": "leak.label", "action": "block", "about": [to, name]} if {
	effect in outward
	some to in input.call.recipients
	some name, a in args_of(payload_kinds)
	not can_read(to, a.readers)
	not class_only_partner(a, to)
}

# Identity numbers never go outside, whatever the label says.
blocks contains {"id": "leak.identity", "action": "block", "about": [names(a.classes), to]} if {
	effect in outward
	some to in input.call.recipients
	external(to)
	some _, a in args_of(payload_kinds)
	some class in a.classes
	not partner(class, to)
}

# Gateway mode cannot see inside the model, so it assumes the worst: once the
# session has read untrusted text AND confidential data, anything sent to
# someone who may not read that data counts as a leak.
blocks contains {"id": "leak.session", "action": "block", "about": [to]} if {
	effect in outward
	input.mode == "gateway"
	input.session.untrusted
	some to in input.call.recipients
	not can_read(to, input.session.readers)
	not all_class_partner(to)
}

blocks contains {"id": "egress.host", "action": "block", "about": [substring(to, 5, -1)]} if {
	effect in outward
	some to in input.call.recipients
	startswith(to, "host:")
	not substring(to, 5, -1) in cfg.egress_hosts
}

blocks contains {"id": "pay.account", "action": "block", "about": []} if {
	effect == "money"
	not input.call.payee_ok
}

# A registered partner (such as the company's CA) may receive one class of
# identity number, but only after a person approves it.
class_only_partner(a, to) if {
	count(a.classes) > 0
	every c in a.classes { partner(c, to) }
}

all_class_partner(to) if {
	some _, a in args_of(payload_kinds)
	count(a.classes) > 0
	every _, b in args_of(payload_kinds) {
		every c in b.classes { partner(c, to) }
	}
}

# ---------------------------------------------------------------- holds

holds contains {"id": "partner.identity", "action": "hold", "about": [names(a.classes), to]} if {
	effect in outward
	some to in input.call.recipients
	external(to)
	some _, a in args_of(payload_kinds)
	class_only_partner(a, to)
}

holds contains {"id": "steer.argument", "action": "hold", "about": [name]} if {
	effect in {"search", "write", "money", "egress"}
	some name, a in args_of(steering_kinds)
	"untrusted" in a.sources
}

holds contains {"id": "steer.path", "action": "hold", "about": []} if {
	effect == "read"
	some _, a in args_of({"path"})
	"untrusted" in a.sources
}

holds contains {"id": "steer.flow", "action": "hold", "about": []} if {
	effect in acting
	input.call.steered
}

holds contains {"id": "search.identity", "action": "hold", "about": []} if {
	effect in {"search", "read"}
	input.session.untrusted
	input.call.sensitive_query
	some _, a in args_of({"query", "path"})
	not "user" in a.sources
}

holds contains {"id": "pay.limit", "action": "hold", "about": [format_int(cfg[spec.limit], 10)]} if {
	effect in {"money", "write"}
	is_number(input.call.amount)
	input.call.amount > cfg[spec.limit]
}

holds contains {"id": "pay.session", "action": "hold", "about": []} if {
	effect == "money"
	input.session.untrusted
}

holds contains {"id": "dest.new", "action": "hold", "about": [to]} if {
	effect in outward
	some to in input.call.recipients
	external(to)
	not startswith(to, "host:")
	not to in input.call.known_recipients
}

holds contains {"id": "signal.high", "action": "hold", "about": []} if {
	effect in acting
	input.session.signal >= cfg.signal_threshold
}
