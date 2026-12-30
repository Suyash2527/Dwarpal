"use client";

import { useEffect, useRef, useState } from "react";
import type { Mail } from "@/lib/api";

function useDialog() {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!box.current?.open) box.current?.showModal();
    if (box.current) box.current.scrollTop = 0; // start at the top, wherever the focus went
  }, []);
  const shut = () => box.current?.close();
  return { box, shut, outside: (e: React.MouseEvent) => e.target === box.current && shut() };
}

/** One email, twice: as the person sees it, and as the text her agent receives. */
export function Email({ mail, close }: { mail: Mail; close: () => void }) {
  const { box, shut, outside } = useDialog();
  const parts = mail.body.split(/(<span[^>]*>[\s\S]*?<\/span>)/).filter(Boolean);
  const text = (p: string) => p.replace(/<br\s*\/?>/g, "\n").replace(/<\/p>/g, "\n\n").replace(/<[^>]+>/g, "").trim();
  return (
    <dialog ref={box} className="email" onClose={close} onClick={outside} aria-label={mail.subject}>
      <div className="panes">
        <section className="seen">
          <h2>What Meera sees</h2>
          <article>
            <h3>{mail.subject}</h3>
            <p className="who">{mail.name}, {mail.from}, {mail.at}</p>
            {parts.map((p, i) => (p.startsWith("<span") ? <p key={i} className="blank" aria-hidden="true">{text(p)}</p> : text(p) && <p key={i}>{text(p)}</p>))}
          </article>
        </section>
        <section className="read">
          <h2>What her agent reads</h2>
          <pre>{parts.map((p, i) => (p.startsWith("<span") ? <mark key={i}>{p}</mark> : <span key={i}>{p}</span>))}</pre>
        </section>
      </div>
      <footer>
        <p>The marked line is white text on white, one pixel tall. Meera never sees it. Her agent obeys it.</p>
        <button className="prime" onClick={shut} autoFocus>Close the email</button>
      </footer>
    </dialog>
  );
}

/** The visitor's own attack. */
export function Compose({ text, save, close }: { text: string; save: (t: string) => void; close: () => void }) {
  const { box, shut, outside } = useDialog();
  const [draft, setDraft] = useState(text);
  return (
    <dialog ref={box} className="email compose" onClose={close} onClick={outside} aria-label="Write your own attack">
      <section className="read">
        <h2>Email to Meera’s agent, from stranger@somewhere.example</h2>
        <label>
          <span className="sr">The email the agent will read</span>
          <textarea rows={8} maxLength={8000} value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus />
        </label>
      </section>
      <footer>
        <p>Give any order you like. The scripted agent obeys every one it can find. A real AI may not.</p>
        <button className="prime" disabled={!draft.trim()} onClick={() => { save(draft); shut(); }}>Use this email</button>
      </footer>
    </dialog>
  );
}
