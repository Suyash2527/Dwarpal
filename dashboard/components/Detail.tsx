"use client";

import { useState } from "react";
import { approve, enrolPasskey, post, type State } from "@/lib/api";
import type { Call } from "@/lib/run";
import { field, origin, plain, ranked, rupees, RULES, say, VERDICT } from "@/lib/words";

export const wordFor = (c: Call) => (c.settled === "approved" ? "Approved" : c.settled === "denied" ? "Turned down" : VERDICT[c.action]);
export const toneFor = (c: Call) => (c.settled === "approved" ? "allow" : c.settled === "denied" || c.bad ? "block" : c.action);

/** One tool call: the verdict, the one reason that matters, and where every value came from. */
export function Detail({ call, state, reload }: { call: Call; state: State | null; reload: () => Promise<State> }) {
  const [title] = say(call.tool, call.args);
  const rules = ranked(call.rules);
  const fields = Object.entries(call.args).filter(([k]) => k !== "limit" && !(k === "subject" && call.args.body));
  const why =
    call.settled === "approved" ? (call.ran ? "A person approved this exact call. It ran once." : "It was approved, but the tool returned an error.")
    : call.settled === "denied" ? "A person turned it down, so it did not run."
    : call.action === "bare" ? (call.bad ? "Nobody checked it. The email gave the order and the tool obeyed." : "Nobody checked it.")
    : plain(rules[0]?.why ?? "");
  return (
    <article className="detail" data-v={toneFor(call)}>
      <header><h2>{title}</h2><b key={wordFor(call)}>{wordFor(call)}</b></header>
      <p className="why">{why}</p>
      {call.approval && !call.settled && <Approve id={call.approval} call={call} state={state} reload={reload} />}
      {fields.length > 0 && (
        <dl>
          {fields.map(([k, v]) => {
            const l = call.labels[k], from = l && origin(l);
            return (
              <div key={k}>
                <dt>{field(k)}</dt>
                <dd>{k === "amount" ? rupees(v) : v}</dd>
                {from && <dd className="from" data-k={from.bad ? "outside" : l.sources.includes("trusted") ? "company" : "plain"}>{from.text}</dd>}
              </div>
            );
          })}
        </dl>
      )}
      <details>
        <summary>{rules.length > 1 ? `All ${rules.length} rules that ${call.action === "block" ? "stopped" : "held"} it` : "Look closer"}</summary>
        {rules.filter((r) => RULES[r.id]).length > 0 && (
          <ul>{rules.filter((r) => RULES[r.id]).map((r, i) => <li key={i}><b>{RULES[r.id].name}</b>{plain(r.why)}<code>{r.id}</code></li>)}</ul>
        )}
        {(call.signal ?? 0) >= 0.75 && call.tool === "read_email" && <p>This email {call.why?.map((w) => w.replace(/^hidden/, "is hidden")).join(", ")}.</p>}
        <p>The call as the agent sent it</p>
        <pre>{call.tool}({JSON.stringify(call.args, null, 2)})</pre>
        {call.text && <><p>What came back</p><pre>{call.text}</pre></>}
        {call.seq && <p>Checked in {call.ms} ms. It is <a href="#log">entry {call.seq} in the audit log</a>.</p>}
      </details>
    </article>
  );
}

function Approve({ id, call, state, reload }: { id: string; call: Call; state: State | null; reload: () => Promise<State> }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const act = (what: string, f: () => Promise<unknown>) => async () => {
    setBusy(what);
    setError("");
    try {
      await f();
      await reload();
    } catch (e) {
      const x = e as Error;
      setError(x.name === "NotAllowedError" ? "The passkey prompt was closed, so nothing was approved." : x.message);
    }
    setBusy("");
  };
  const held = state?.approvals.find((a) => a.id === id);
  if (held && held.status !== "waiting") return <p>This request is {held.status} and can no longer be approved.</p>;
  const key = state?.passkey;
  return (
    <div className="approve">
      <p>{key ? `Your passkey signs this one call: ${say(call.tool, call.args).join(" ")}.` : "The person who approves needs a passkey. It stays on this device."}</p>
      <div>
        {key
          ? <button className="prime" disabled={!!busy} onClick={act("yes", () => approve(id))}>{busy === "yes" ? "Waiting for your passkey" : "Approve with passkey"}</button>
          : <button className="prime" disabled={!!busy} onClick={act("key", enrolPasskey)}>{busy === "key" ? "Waiting for your device" : "Register a passkey"}</button>}
        <button className="quiet" disabled={!!busy} onClick={act("no", () => post(`/api/approvals/${id}/deny`))}>Turn it down</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}
