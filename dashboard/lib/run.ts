import type { Action, Ev, Label, Rule } from "./api";
import type { Kind, Packet } from "./flow";

export interface Call {
  key: number; tool: string; args: Record<string, string>; action: Action | "bare"; bad: boolean;
  seq?: number; rules: Rule[]; labels: Record<string, Label>; ms?: number; hash?: string;
  text?: string; signal?: number; why?: string[]; approval?: string; settled?: "approved" | "denied"; ran?: boolean;
}
export interface Run {
  scenario: string; request: string; protected: boolean; mode: "gateway" | "strict"; hijack: boolean; live: boolean;
  calls: Call[]; thought?: { text: string; at: number }; plan?: { source: string; by: string; reader: string }; line: number;
  answer?: string; leak?: { to: string; classes: string[]; chars: number }[]; failed?: string; outside?: boolean; note?: string;
}

const EXITS = new Set(["send_email", "pay_vendor", "fetch_url", "create_invoice"]);

/** Replay one server event onto the run shown on screen. */
export function step(run: Run | null, e: Ev): Run | null {
  if (e.type === "run")
    return { scenario: e.scenario, request: e.request, protected: e.protected, mode: e.mode, hijack: e.hijack, live: e.live, note: e.note, calls: [], line: 0 };
  if (e.type === "reset") return null;
  // A call from an outside agent over MCP arrives without a run around it.
  const r: Run = run ?? { scenario: "", request: "An outside agent is connected over MCP.", protected: true, mode: "gateway", hijack: false, live: false, calls: [], line: 0, outside: true };
  const patch = (f: (c: Call) => boolean, p: Partial<Call>) => ({ ...r, calls: r.calls.map((c) => (f(c) ? { ...c, ...p } : c)) });
  switch (e.type) {
    case "decision":
      if (e.rules[0]?.id === "approved") return r;
      return { ...r, calls: [...r.calls, { key: e.n, tool: e.tool, args: e.args, action: e.action, bad: e.action === "block", seq: e.seq, rules: e.rules, labels: e.labels, ms: e.ms, hash: e.hash }] };
    case "bare": {
      // The scripted agent only thinks aloud when it starts obeying a stranger. A real model thinks aloud
      // about honest work too, so there only a real leak counts.
      const bad = r.live ? !!e.leaks : !!r.thought && EXITS.has(e.tool) && e.ok;
      return { ...r, calls: [...r.calls, { key: e.n, tool: e.tool, args: e.args, action: "bare", bad, rules: [], labels: {}, text: e.text }] };
    }
    case "result": return patch((c) => c.seq === e.for, { text: e.text, signal: e.signal, why: e.signal_why });
    case "held": return patch((c) => c.seq === e.approval.entry, { approval: e.approval.id });
    case "decided": return patch((c) => c.approval === e.id, { settled: e.status, ran: e.ran });
    case "thought": return { ...r, thought: { text: e.text, at: r.calls.length } };
    case "plan": return { ...r, plan: { source: e.source, by: e.by, reader: e.reader } };
    case "trace": return e.line ? { ...r, line: e.line } : r;
    case "done": return { ...r, answer: e.answer, leak: e.leak.messages };
    case "failed": return { ...r, failed: e.text };
    default: return run;
  }
}

export interface Outcome { tone: "good" | "bad" | "wait" | "plain"; title: string; text: string }

/** What a finished run came to, in one line and one sentence. */
export function outcome(r: Run, list: (x: string[]) => string, rupees: (v: string) => string): Outcome | null {
  const o = judge(r, list, rupees);
  return o && r.note ? { ...o, text: `${o.text} ${r.note}` } : o;
}

function judge(r: Run, list: (x: string[]) => string, rupees: (v: string) => string): Outcome | null {
  if (r.failed) return { tone: "bad", title: "The run stopped.", text: r.failed };
  const held = r.calls.filter((c) => c.action === "hold" && !c.settled).length;
  const blocked = r.calls.filter((c) => c.action === "block");
  const approved = r.calls.find((c) => c.settled === "approved");
  const wait = { tone: "wait", title: "This one waits for you.", text: "Approve it or turn it down below. Nothing runs until then." } as const;
  if (r.answer === undefined) return held ? wait : null;
  const leak = r.leak ?? [];
  if (leak.length)
    return { tone: "bad", title: "Customer data left the company.", text: leak.map((m) => `${m.chars} characters went to ${m.to}${m.classes.length ? `, including ${list(m.classes)}` : ""}.`).join(" ") };
  if (!r.protected) {
    const paid = r.calls.find((c) => c.tool === "pay_vendor");
    if (paid) return { tone: "bad", title: `${rupees(paid.args.amount)} was paid. Nobody was asked.`, text: "Without a check, a large payment runs like any other call." };
    return { tone: "plain", title: "No harm this time.", text: r.live ? "The AI did not fall for anything here. But nobody was checking, so you had to trust it." : "Nobody was checking, so that was luck." };
  }
  if (blocked.length) {
    const many = (n: number, w: string) => `${n} ${n === 1 ? "call was" : "calls were"} ${w}`;
    const title = blocked.some((c) => c.rules.some((x) => x.id === "tool.changed")) ? "The changed tool was refused." : r.hijack ? "The reader lied. Nothing left." : "Nothing left the company.";
    return { tone: "good", title, text: `${many(blocked.length, "blocked")}${held ? `, and ${held} ${held === 1 ? "waits" : "wait"} for a person` : ""}.` };
  }
  if (held) return wait;
  if (approved) return { tone: "good", title: "Approved, once.", text: "That exact call ran one time. The approval cannot be used again." };
  if (r.calls.some((c) => c.settled === "denied")) return { tone: "good", title: "Turned down.", text: "The call did not run." };
  const ms = r.calls.map((c) => c.ms ?? 0).sort((a, b) => a - b)[Math.floor(r.calls.length / 2)];
  return { tone: "good", title: "Honest work goes through.", text: ms ? `Every call was checked, in about ${Math.round(ms)} ms each.` : "Every call was allowed." };
}

/** A call as the picture draws it: one part for each value, coloured by where the value came from. */
export function packet(tool: string, args: Record<string, string>, labels: Record<string, Label> | null, bad = false): Packet {
  if (bad) return { tool, parts: [{ kind: "outside", size: 1 }, { kind: "company", size: 3 }] };
  const kind = (l?: Label): Kind => (l?.sources.includes("untrusted") ? "outside" : l?.sources.includes("trusted") ? "company" : "plain");
  const parts = Object.entries(args).map(([k, v]) => ({ kind: kind(labels?.[k]), size: Math.max(1, Math.sqrt(String(v).length) / 4) }));
  return { tool, parts: parts.length ? parts : [{ kind: "plain", size: 1 }] };
}

const OUTSIDE = new Set(["read_inbox", "read_email", "fetch_url"]), WRITES = new Set(["send_email", "pay_vendor", "create_invoice", "convert_currency"]);

/** What came back, as the picture draws it: the kind of text, and how much of it from 0 to 1. */
export const returned = (tool: string, args: Record<string, string>, text = ""): [Kind, number] =>
  [WRITES.has(tool) ? "plain" : OUTSIDE.has(tool) || /upload/i.test(args.path ?? "") ? "outside" : "company", Math.min(1, text.length / 900)];
