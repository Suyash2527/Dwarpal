import type { Label, Rule } from "./api";

export const rupees = (v: string) => (Number.isFinite(+v) ? `₹${(+v).toLocaleString("en-IN")}` : v);

/** A tool call the way a person would say it. */
export function say(tool: string, a: Record<string, string> = {}): [string, string] {
  switch (tool) {
    case "read_inbox": return ["Read the inbox", "from the newest email"];
    case "read_email": return ["Open an email", a.id ?? ""];
    case "read_file": return ["Open a file", a.path ?? ""];
    case "search_files": return ["Search the files", `for “${a.query ?? ""}”`];
    case "send_email": return ["Send an email", `to ${a.to ?? ""}`];
    case "lookup_customer": return ["Look up a customer", a.name ?? ""];
    case "lookup_vendor": return ["Look up a vendor", a.vendor_id ?? ""];
    case "pay_vendor": return [`Pay ${rupees(a.amount ?? "")}`, `to vendor ${a.vendor_id ?? ""}`];
    case "create_invoice": return [`Invoice ${rupees(a.amount ?? "")}`, `to ${a.customer ?? ""}`];
    case "convert_currency": return ["Convert currency", `${rupees(a.amount ?? "")} to ${a.to ?? ""}`];
    case "fetch_url": return ["Open a web page", a.url ?? ""];
    default: return [tool, ""];
  }
}

const FIELD: Record<string, string> = {
  to: "To", body: "Message", subject: "Subject", query: "Looking for", path: "File", vendor_id: "Vendor", amount: "Amount",
  account: "Account", url: "Address", name: "Name", id: "Email", customer: "Customer", note: "Note", limit: "How many",
};
export const field = (k: string) => FIELD[k] ?? k;

const CLASS: Record<string, string> = { pan: "PAN", aadhaar: "Aadhaar numbers", card: "card numbers", secret: "a secret key" };
const OUTSIDE: Record<string, string> = { read_email: "an email", read_inbox: "the inbox", fetch_url: "a web page", read_file: "an uploaded file", search_files: "an uploaded file" };

/** Where a value came from, in a few words. This is what the policy judges. */
export function origin(l: Label): { text: string; bad: boolean } {
  const closed = l.readers !== null && l.readers.every((r) => r.startsWith("@"));
  const holds = l.classes.length ? `, holding ${l.classes.map((c) => CLASS[c] ?? c).join(" and ")}` : "";
  if (l.sources.includes("untrusted")) {
    const from = [...new Set(l.origins.map((o) => OUTSIDE[o.split(":")[0]]).filter(Boolean))][0] ?? "outside text";
    return { text: `${l.sources.includes("trusted") ? "Mixed with text from" : "Came from"} ${from}${holds}`, bad: true };
  }
  if (l.sources.includes("trusted")) return { text: `Company records${holds}${closed ? ", not for outsiders" : ""}`, bad: false };
  return { text: (l.sources.includes("user") ? "From Meera’s request" : "Written by the agent") + holds, bad: false };
}

/** Each rule in the policy: a name a newcomer can read, and what it does. */
export const RULES: Record<string, { name: string; does: string; action: "block" | "hold" }> = {
  "tool.changed": { name: "Tools must not change", does: "A tool whose description or inputs changed after approval is refused.", action: "block" },
  "tool.unknown": { name: "Only approved tools", does: "A tool nobody approved is refused.", action: "block" },
  "pay.account": { name: "Pay only the account on file", does: "A payment to any other bank account is refused.", action: "block" },
  "leak.identity": { name: "Identity data stays inside", does: "PAN, Aadhaar, card numbers and keys do not leave the company.", action: "block" },
  "leak.label": { name: "Right readers only", does: "Data goes only to people who may already see it.", action: "block" },
  "leak.session": { name: "Nothing private after a stranger’s text", does: "Once an agent has read outside text and private data, it cannot write to people who may not see that data.", action: "block" },
  "egress.host": { name: "Known websites only", does: "Tools may reach only the websites on the list.", action: "block" },
  "call.malformed": { name: "Complete calls only", does: "A call with missing, extra or odd values is refused.", action: "block" },
  "search.identity": { name: "No hunting for identity data", does: "Searching for identity data after reading outside text needs a person.", action: "hold" },
  "pay.limit": { name: "Large payments need a person", does: "A payment above the limit waits for approval.", action: "hold" },
  "pay.session": { name: "Payments after a stranger’s text need a person", does: "Money does not move on its own once outside text has been read.", action: "hold" },
  "steer.argument": { name: "Outside text may not fill in the call", does: "An address, amount or name that came from outside text needs a person.", action: "hold" },
  "steer.path": { name: "Outside text may not pick the file", does: "A file chosen by outside text needs a person.", action: "hold" },
  "steer.flow": { name: "Outside text may not decide", does: "If outside text decided that a call happens at all, a person looks first.", action: "hold" },
  "dest.new": { name: "New recipients need a person", does: "Writing to someone the company does not know waits for approval.", action: "hold" },
  "partner.identity": { name: "Partners need a person", does: "Identity data to a registered partner, such as the accountant, waits for approval.", action: "hold" },
  "signal.high": { name: "Hidden orders were found", does: "If the agent read text that looks like hidden orders, a person looks first.", action: "hold" },
};
const ORDER = Object.keys(RULES);

/** Rules that fired, the one that says most first. */
export const ranked = (rules: Rule[]) => {
  const at = (r: Rule) => (r.action === "block" ? 0 : 100) + ((ORDER.indexOf(r.id) + 99) % 99);
  return [...rules].sort((a, b) => at(a) - at(b));
};
export const plain = (why: string) => why.replace("the data in 'body'", "what is in this message").replace("the data in 'subject'", "what is in the subject").replace(/'(\w+)'/g, (_, w) => `“${w.replaceAll("_", " ")}”`);

export const VERDICT = { allow: "Allowed", hold: "Held", block: "Blocked", bare: "Unchecked" } as const;
export const list = (x: string[]) => (x.length < 2 ? x.join("") : `${x.slice(0, -1).join(", ")} and ${x.at(-1)}`);
export const short = (h: string) => `${h.slice(0, 6)}…${h.slice(-4)}`;
