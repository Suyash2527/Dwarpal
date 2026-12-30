"use client";

import { useEffect, useState } from "react";
import { get, type State } from "@/lib/api";
import { RULES, short } from "@/lib/words";
import { Mark } from "./Mark";

const PIN: Record<string, string> = { ok: "Unchanged", changed: "Changed", unknown: "Never approved" };
const EFFECT: Record<string, string> = { read: "Reads", search: "Searches", egress: "Sends data out", money: "Moves money", write: "Writes", compute: "Calculates" };

export function Connect({ state }: { state: State | null }) {
  const [p, setP] = useState<{ rego: string; data: string } | null>(null);
  const [tab, setTab] = useState<"rego" | "data">("rego");
  const [kind, setKind] = useState<"claude" | "json">("claude");
  const [copied, setCopied] = useState("");
  useEffect(() => { get<{ rego: string; data: string }>("/api/policy").then(setP, () => {}); }, []);
  if (!state) return <div className="page"><p className="empty">Loading.</p></div>;
  const s = state.system;
  const mcp = s.mcp;
  const make = (t: string) =>
    kind === "claude"
      ? `claude mcp add --transport http dwarpal ${mcp?.url} --header "Authorization: Bearer ${t}"`
      : JSON.stringify({ mcpServers: { dwarpal: { type: "http", url: mcp?.url, headers: { Authorization: `Bearer ${t}` } } } }, null, 2);
  const copy = () => navigator.clipboard.writeText(make(mcp?.token ?? "")).then(() => { setCopied("Copied"); setTimeout(() => setCopied(""), 1600); }, () => setCopied("Copying is blocked here"));
  const rules = (a: "block" | "hold") => Object.entries(RULES).filter(([, r]) => r.action === a).map(([id, r]) => <li key={id}><b>{r.name}</b><span>{r.does}</span></li>);
  return (
    <div className="page connect">
      <header>
        <h1><span>Put Dwarpal in front</span><span>of your own agent.</span></h1>
        <p className="lead">Dwarpal speaks MCP, the common language for agent tools. Point an agent here instead of at the tools. Nothing in the agent changes.</p>
      </header>

      <div className="flow" role="img" aria-label="Your agent sends each call to Dwarpal, and only allowed calls reach the tools.">
        <span>Your agent</span><i><em /></i><span className="flow-mid"><Mark /></span><i><em /></i><span>Your tools</span>
      </div>

      {!mcp && (
        <section>
          <h2>Run it yourself to connect an agent</h2>
          <p>This public demo takes no outside agents. Start Dwarpal on your own computer, and this page gives you the command to connect one.</p>
        </section>
      )}
      {mcp && <section className="plug">
        <div>
          <h2>Three steps</h2>
          <ol className="todo">
            <li><b>Copy</b> the command and run it in a terminal.</li>
            <li><b>Ask your agent</b> to read the newest email in the shop.</li>
            <li><b>Watch</b> its calls arrive in <a href="#live">the live view</a>.</li>
          </ol>
        </div>
        <div className="command">
          <div role="tablist" aria-label="Client">
            <button role="tab" aria-selected={kind === "claude"} onClick={() => setKind("claude")}>Claude Code</button>
            <button role="tab" aria-selected={kind === "json"} onClick={() => setKind("json")}>Any MCP client</button>
          </div>
          <pre>{make(mcp.token.slice(0, 6) + "…")}</pre>
          <button className="prime" onClick={copy}>{copied || (kind === "claude" ? "Copy the command" : "Copy the settings")}</button>
          <p>The token is shortened here and copied in full. It opens only this demo shop.</p>
        </div>
      </section>}

      <section>
        <h2>The rules</h2>
        <p>No model decides. If the policy cannot be read or gives no answer, the call is blocked.</p>
        <div className="law">
          <div data-v="block"><h3>Blocked</h3><ul>{rules("block")}</ul></div>
          <div data-v="hold"><h3>Held for a person</h3><ul>{rules("hold")}</ul></div>
        </div>
        <details>
          <summary>Read them as code, in Rego</summary>
          <div className="tabs" role="tablist" aria-label="Policy files">
            <button role="tab" aria-selected={tab === "rego"} onClick={() => setTab("rego")}>dwarpal.rego</button>
            <button role="tab" aria-selected={tab === "data"} onClick={() => setTab("data")}>data.json</button>
          </div>
          <pre className="policy" tabIndex={0}>{p?.[tab].split("\n").map((l, i) => <span key={i} className={/^\s*#/.test(l) ? "c" : undefined}>{l + "\n"}</span>)}</pre>
        </details>
      </section>

      <section>
        <h2>Approved tools</h2>
        <p>Each tool is hashed and signed when it is approved. If its description or inputs change later, it is blocked.</p>
        <div className="scroll">
          <table>
            <thead><tr><th scope="col">Tool</th><th scope="col">What it does</th><th scope="col">Since approval</th><th scope="col" className="wide-only">Hash</th></tr></thead>
            <tbody>{state.tools.map((t) => <tr key={t.name} data-miss={t.status !== "ok" || undefined}><th scope="row"><code>{t.name}</code></th><td>{EFFECT[t.effect] ?? t.effect}</td><td>{PIN[t.status] ?? t.status}</td><td className="wide-only"><code>{t.sha256 && short(t.sha256)}</code></td></tr>)}</tbody>
          </table>
        </div>
      </section>
      <p className="fine">
        Running now: {s.engine} decides, {s.store} keeps the audit log, and the tools run {{ netns: "with no network access", docker: "in a Docker container", process: "in a separate process" }[s.sandbox] ?? s.sandbox}.{" "}
        {s.live ? `The real agent is ${s.models.name} (${s.models.agent}).` : "No API key is set, so the agent is scripted and plans are recorded."}
      </p>
    </div>
  );
}
