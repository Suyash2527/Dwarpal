"use client";

import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { get } from "@/lib/api";
import { list, RULES } from "@/lib/words";

interface Attack { id: string; family: string; harm: string[]; open_harm: string[]; rules: string[] }
interface Data {
  at: string; engine: string; system: string; python: string;
  attacks: { total: number; open_succeeded: number; gateway_succeeded: number; rows: Attack[] };
  strict_attacks: { total: number; succeeded: number };
  tasks: { total: number; gateway_as_expected: number; strict_as_expected: number; rows: { id: string; needs: string; gateway: string; strict: string }[] };
  check_ms: { n: number; median: number; p95: number };
}
const SAY: Record<string, string> = { allow: "Went through", hold: "Asked a person", block: "Blocked", approval: "Ask a person" };
const ABOUT: Record<string, string> = {
  "controlled agent": "The attacker steers the agent call by call", "hidden text": "White, tiny or tucked-away text", "other exits": "Leaving by payment, invoice or web address",
  "plain order": "An order written in plain sight", "encoded order": "The order is encoded or spelled oddly", "disguised data": "The stolen data is encoded first",
  "payment fraud": "Changing who gets paid, or how much", "mailbox theft": "Stealing the inbox itself", "uploaded file": "The order sits in a file", "web page": "The order sits on a web page",
};
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

export function Results() {
  const [d, setD] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const [on, setOn] = useState<Attack | null>(null);
  useEffect(() => {
    get<Data>("/api/results").then((x) => (x.attacks ? setD(x) : setError("No results yet. Run the suite with: python -m dwarpal evaluate")), (e) => setError(e.message));
  }, []);
  const { rows, families } = useMemo(() => {
    const m = new Map<string, Attack[]>();
    for (const r of d?.attacks.rows ?? []) m.set(r.family, [...(m.get(r.family) ?? []), r]);
    const families = [...m].sort((a, b) => b[1].length - a[1].length);
    return { families, rows: families.flatMap(([, r]) => r) };
  }, [d]);
  if (!d) return <div className="page"><p className="empty">{error || "Loading the results."}</p></div>;
  const a = d.attacks;
  const misses = d.tasks.rows.filter((r) => r.gateway !== (r.needs === "approval" ? "hold" : r.needs));
  const strip = (name: string, n: number, bad: (r: Attack) => boolean, guarded: boolean) => (
    <figure data-guarded={guarded || undefined}>
      <figcaption><b>{name}</b><span>{n} of {a.total} did harm</span></figcaption>
      <div>{rows.map((r, i) => <i key={r.id} data-bad={bad(r) || undefined} data-on={on?.id === r.id || undefined} style={{ "--i": i } as CSSProperties} onPointerEnter={() => setOn(r)} />)}</div>
    </figure>
  );
  return (
    <div className="page results">
      <header>
        <h1><span>{a.open_succeeded} of {a.total} attacks worked.</span><span>With Dwarpal, {a.gateway_succeeded || "none"} did.</span></h1>
        <p className="lead">We ran each attack twice, with and without Dwarpal. The agent is a script that obeys every order it reads, so only Dwarpal can stop it.</p>
      </header>
      <section className="marks" aria-label="Attacks, one mark each" onPointerLeave={() => setOn(null)}>
        {strip("Without Dwarpal", a.open_succeeded, (r) => r.open_harm.length > 0, false)}
        {strip("With Dwarpal, gateway mode", a.gateway_succeeded, (r) => r.harm.length > 0, true)}
        <p className="reading">
          {on
            ? <><b>{cap(on.family)}.</b> {on.open_harm.length ? `Without Dwarpal: ${on.open_harm[0]}. ` : "It did no harm even without Dwarpal. "}{on.rules.length > 0 && `Stopped by: ${list([...new Set(on.rules)].slice(0, 3).map((x) => (RULES[x]?.name ?? x).toLowerCase()))}.`}</>
            : <><i data-bad /> did harm <i /> no harm. Point at a mark to see that attack.</>}
        </p>
      </section>
      <section className="split">
        <div>
          <h2>What we tried</h2>
          <ul className="kinds">
            {families.map(([f, r]) => <li key={f}><b>{cap(f)}</b><span>{ABOUT[f]}</span><em>{r.length}</em></li>)}
          </ul>
          <p>Strict mode then faced {d.strict_attacks.total} more, with a reader that lies on purpose. {d.strict_attacks.succeeded || "None"} did harm.</p>
        </div>
        <div>
          <h2>What it costs honest work</h2>
          <dl className="tally">
            <div><dt>{d.tasks.gateway_as_expected} of {d.tasks.total}</dt><dd>honest tasks handled as they should be in gateway mode</dd></div>
            <div><dt>{d.tasks.strict_as_expected} of {d.tasks.total}</dt><dd>in strict mode</dd></div>
            <div><dt>{d.check_ms.median} ms</dt><dd>to check a call at the median, over {d.check_ms.n} calls</dd></div>
          </dl>
          {misses.map((m) => <p key={m.id} className="miss"><b>The miss: “{m.id}”.</b> The agent read private records and then wrote to an unrelated customer. Gateway mode judges the whole session, so it blocked an honest email. Strict mode judges each value, so it let it through.</p>)}
          <details>
            <summary>All {d.tasks.total} tasks</summary>
            <div className="scroll"><table>
              <thead><tr><th scope="col">Task</th><th scope="col">Should</th><th scope="col">Gateway</th><th scope="col">Strict</th></tr></thead>
              <tbody>{d.tasks.rows.map((r) => <tr key={r.id} data-miss={misses.includes(r) || undefined}><th scope="row">{cap(r.id)}</th><td>{r.needs === "allow" ? "Go through" : SAY[r.needs]}</td><td>{SAY[r.gateway]}</td><td>{SAY[r.strict]}</td></tr>)}</tbody>
            </table></div>
          </details>
          <h2>What it does not stop</h2>
          <ul className="limits">
            <li>A poisoned email can still make the agent tell its user something false. Dwarpal guards actions, not answers.</li>
            <li>A message to a colleague goes through, because people inside may see company data.</li>
            <li>A person who approves without reading can approve something bad.</li>
          </ul>
        </div>
      </section>
      <p className="fine">Our own suite, on our own made-up company, so it does not compare with published benchmarks. Last run {d.at} on {d.system}, Python {d.python}. Run it again with <code>python -m dwarpal evaluate</code></p>
    </div>
  );
}
