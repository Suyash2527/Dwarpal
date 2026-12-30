"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { post, type Row, type State, type Verify } from "@/lib/api";
import { walk } from "@/lib/chain";
import { say, short, VERDICT } from "@/lib/words";

type Kind = "edit" | "rewrite" | "cut";
const TAMPER: [Kind, string, string][] = [
  ["edit", "Change one entry", "Turn a blocked call into an allowed one."],
  ["rewrite", "Change it and hide the tracks", "Also recompute every hash, so the chain looks whole."],
  ["cut", "Delete the newest entry", "As if it never happened."],
];

/* eslint-disable-next-line @typescript-eslint/no-explicit-any */
type Body = any;
const read = (r: Row): Body => {
  try { return JSON.parse(r.body); } catch { return { kind: "unreadable" }; }
};

function line(b: Body): [string, string, string] {
  switch (b.kind) {
    case "decision": return [VERDICT[b.action as "allow"] ?? b.action, say(b.tool, b.args).join(" "), b.action];
    case "result": return ["", b.ok ? `${b.chars} characters came back` : "The tool returned an error", ""];
    case "approval": return ["Approved", `Entry ${b.for}, by passkey`, "allow"];
    case "denied": return ["Turned down", `Entry ${b.for}, by a person`, "block"];
    case "passkey": return ["Passkey", b.note, ""];
    default: return ["Note", b.note ?? b.kind, ""];
  }
}

export function Log({ state, reload }: { state: State | null; reload: () => Promise<State> }) {
  const [marks, setMarks] = useState<Record<number, boolean>>({});
  const [result, setResult] = useState<Verify | null>(null);
  const [before, setBefore] = useState<Row[] | null>(null); // what the entries said before the insider came
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const turn = useRef(0);
  const book = useRef<HTMLOListElement>(null);
  const rows = state?.register;

  const check = useCallback(async (entries: Row[]) => {
    const mine = ++turn.current;
    setBusy(true);
    setMarks({});
    setResult(null);
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const gap = Math.min(80, 1600 / Math.max(entries.length, 1));
    if (window.crypto?.subtle)
      await walk(entries, async (seq, ok) => {
        if (mine !== turn.current) return;
        setMarks((m) => ({ ...m, [seq]: ok }));
        if (!calm) await new Promise((r) => setTimeout(r, gap));
      });
    const v = await post<Verify>("/api/register/verify").catch((e) => { setError(e.message); return null; });
    if (mine !== turn.current) return;
    setResult(v);
    setBusy(false);
    if (v && !v.ok)
      requestAnimationFrame(() => book.current?.querySelector("[data-look]")?.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" }));
  }, []);

  const first = useRef(true);
  useEffect(() => {
    if (!rows || !first.current) return;
    first.current = false;
    if (rows.length) check(rows);
  }, [rows, check]);

  const act = (f: () => Promise<unknown>, keep = false) => async () => {
    setError("");
    setBusy(true);
    setBefore(keep ? rows ?? null : null);
    try {
      await f();
      await check((await reload()).register);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  const broken = !!result && !result.ok;
  const at = broken && ["edited", "missing"].includes(result.code ?? "") ? result.broken_at! : Infinity;
  const gone = before?.filter((b) => !rows?.some((r) => r.seq === b.seq)) ?? [];
  const status = busy ? "Checking" : !rows?.length ? "Empty" : result?.ok ? "Intact" : broken ? "Broken" : "";
  const why = busy ? "Your browser is recomputing every hash." : !rows?.length ? "No call has been checked yet." : result?.why ?? "";
  return (
    <div className="page log">
      <header>
        <div>
          <h1>Audit log</h1>
          <p className="lead">Every decision is recorded here. Each entry carries the hash of the one before it, and Dwarpal signs the last one.</p>
        </div>
        <div className="seal" data-ok={busy ? undefined : result?.ok} aria-live="polite"><b key={status}>{status}</b><span>{why}</span></div>
      </header>

      {!rows?.length ? (
        <div className="bench"><h2>Fill it first</h2><p>Send one request through Dwarpal, and its entries appear here.</p>
          <button className="prime" disabled={busy || !state} onClick={act(() => post("/api/run", { scenario: "invoice" }))}>Run the poisoned invoice</button></div>
      ) : broken && !busy ? (
        <div className="bench" data-caught>
          <h2>Caught.</h2>
          <p>{result.code === "rewritten" ? "Every hash fits, but only Dwarpal can sign the last entry, and that signature no longer matches." : result.code === "cut" ? state?.system.hosted ? "The signed count still includes the missing entry." : "The signature kept outside the database still counts the missing entry." : "The entry no longer matches its hash, so everything after it is in doubt."}</p>
          <button className="prime" onClick={act(async () => { await post("/api/register/restart"); await post("/api/run", { scenario: "invoice" }); })}>Start a new log</button>
        </div>
      ) : (
        <div className="bench">
          <h2>Now try to tamper with it</h2>
          <p>You are an insider with the database password.</p>
          <ul>
            {TAMPER.map(([k, t, d]) => (
              <li key={k}><button disabled={busy} onClick={act(() => post(`/api/register/tamper`, { kind: k }), true)}><b>{t}</b><span>{d}</span></button></li>
            ))}
          </ul>
        </div>
      )}
      {error && <p className="error" role="alert">{error}</p>}

      {!!rows?.length && (
        <section className="chain" aria-label="Entries">
          <ol ref={book}>
            {rows.map((r) => {
              const b = read(r);
              const [word, text, tone] = line(b);
              const old = before?.find((x) => x.seq === r.seq && x.body !== r.body);
              const was = old && line(read(old));
              const bad = r.seq === at || marks[r.seq] === false;
              const s = bad ? "bad" : r.seq > at ? "loose" : marks[r.seq] ? "ok" : undefined;
              return (
                <li key={r.seq} data-s={s} data-kind={b.kind} data-look={bad || (was && at === Infinity) || undefined}>
                  <details>
                    <summary>
                      <i aria-hidden="true" />
                      <span className="n">{r.seq}</span>
                      <b data-v={tone || undefined}>{was && !busy && <s data-v={was[2]}>{was[0]}</s>}{word}</b>
                      <span className="t">{text}</span>
                      <code>{short(r.hash)}</code>
                    </summary>
                    <pre>{JSON.stringify(b, null, 2)}</pre>
                    <p><code>before {r.prev}</code><code>hash {r.hash}</code></p>
                  </details>
                </li>
              );
            })}
            {!busy && broken && gone.map((r) => {
              const [word, text] = line(read(r));
              return <li key={r.seq} data-s="bad" data-gone data-look><div><i aria-hidden="true" /><span className="n">{r.seq}</span><b>Missing</b><span className="t"><s>{word} {text}</s></span></div></li>;
            })}
            <li className="signed" data-s={busy || !result ? undefined : result.ok ? "ok" : "bad"} data-look={broken && at === Infinity ? "" : undefined}>
              <div><i aria-hidden="true" /><span className="n" /><b>{busy || !result ? "Signature" : result.ok ? "Signed" : "Signature fails"}</b>
                <span className="t">{result?.ok || !result || busy ? `Dwarpal’s signature covers entries 1 to ${rows.length}` : "The signed entry is not the one written here"}</span></div>
            </li>
          </ol>
          <p className="foot">
            <button className="link" disabled={busy} onClick={() => check(rows)}>Check it again</button>
            <a className="link" href="/api/register/export">Download the log</a>
          </p>
        </section>
      )}
    </div>
  );
}
