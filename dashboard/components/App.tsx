"use client";

import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { get, type Ev, type State } from "@/lib/api";
import type { Flow } from "@/lib/flow";
import { packet, returned, step, type Run } from "@/lib/run";
import { Connect } from "./Connect";
import { Live } from "./Live";
import { Log } from "./Log";
import { Mark } from "./Mark";
import { Results } from "./Results";

const VIEWS = { live: "Live", log: "Audit log", results: "Results", connect: "Connect" } as const;
type View = keyof typeof VIEWS;

export function App() {
  const [view, setView] = useState<View>("live");
  const [state, setState] = useState<State | null>(null);
  const [run, dispatch] = useReducer(step, null);
  const [playing, setPlaying] = useState(false);
  const [lost, setLost] = useState(false);
  const scene = useRef<Flow | null>(null);
  const queue = useRef<Ev[]>([]);
  const seen = useRef(0);
  const pumping = useRef(false);
  const fast = useRef(false);
  const live = useRef<Run | null>(null);

  const load = useCallback(async () => {
    const s = await get<State>("/api/state");
    setState(s);
    setLost(false);
    return s;
  }, []);

  /** One event: move the picture first, then write down what happened. */
  const act = useCallback(async (e: Ev) => {
    const put = () => {
      live.current = step(live.current, e);
      dispatch(e);
    };
    const g = scene.current;
    if (!g || fast.current || document.hidden || !g.visible) {
      put();
      if (e.type === "done") g?.setOpen(!e.protected);
      return;
    }
    if (e.type === "run") {
      g.setOpen(!e.protected);
      g.fresh();
      put();
      await new Promise((r) => setTimeout(r, 800));
    } else if (e.type === "decision") {
      if (e.rules[0]?.id === "approved") return put();
      await g.play(packet(e.tool, e.args, e.labels), e.action, put);
    } else if (e.type === "result") {
      const c = live.current?.calls.find((x) => x.seq === e.for);
      put();
      if (!c) return;
      g.back(c.tool, ...returned(c.tool, c.args, e.text), true);
      await new Promise((r) => setTimeout(r, 620));
    } else if (e.type === "bare") {
      const next = step(live.current, e)!, bad = next.calls[next.calls.length - 1].bad;
      await g.play(packet(e.tool, e.args, null, bad), bad ? "leak" : "bare", put);
      g.back(e.tool, ...returned(e.tool, e.args, e.text), false);
      await new Promise((r) => setTimeout(r, 620));
    } else if (e.type === "decided") {
      g.settle(e.status === "approved");
      put();
    } else if (e.type === "thought") {
      put();
      await new Promise((r) => setTimeout(r, 900));
    } else {
      if (e.type === "reset") g.clear();
      put();
    }
  }, []);

  const pump = useCallback(async () => {
    if (pumping.current) return;
    pumping.current = true;
    setPlaying(true);
    while (queue.current.length) await act(queue.current.shift()!);
    pumping.current = false;
    fast.current = false;
    setPlaying(false);
    load().catch(() => setLost(true));
  }, [act, load]);

  useEffect(() => {
    let es: EventSource | undefined;
    let gone = false;
    let sleep: (() => void) | undefined;
    const take = (e: Ev) => {
      if (e.n <= seen.current) return;
      seen.current = e.n;
      queue.current.push(e);
      pump();
    };
    (async () => {
      try {
        const s = await load();
        seen.current = s.events.at(-1)?.n ?? 0;
      } catch {
        setLost(true);
      }
      if (gone) return;
      // On every (re)connect, catch up from the server's list first. Anything
      // that streams in meanwhile waits, so no event is skipped or reordered.
      let early: Ev[] | null = [];
      const connect = () => {
        es?.close();
        early = [];
        es = new EventSource("/api/events");
        es.onmessage = (m) => (early ? early.push(JSON.parse(m.data)) : take(JSON.parse(m.data)));
        es.addEventListener("again", connect); // the host ends long connections, so the server asks for a new one
        es.onerror = () => {
          early = [];
          setLost(true);
        };
        es.onopen = opened;
      };
      const opened = async () => {
        const s = await load().catch(() => null);
        const newest = Math.max(s?.events.at(-1)?.n ?? 0, early?.at(-1)?.n ?? 0);
        if (s && newest < seen.current) seen.current = 0; // the server restarted and counts from one again
        const missed = [...(s?.events ?? []), ...(early ?? [])];
        early = null;
        missed.forEach(take);
      };
      connect();
      // A tab nobody looks at should not keep a server awake. Coming back catches up on everything.
      let nap: ReturnType<typeof setTimeout> | undefined;
      sleep = () => {
        clearTimeout(nap);
        if (document.hidden) nap = setTimeout(() => es?.close(), 60_000);
        else if (es?.readyState === EventSource.CLOSED) connect();
      };
      document.addEventListener("visibilitychange", sleep);
    })();
    return () => {
      gone = true;
      if (sleep) document.removeEventListener("visibilitychange", sleep);
      es?.close();
    };
  }, [load, pump]);

  useEffect(() => {
    const go = (e?: Event) => {
      const v = location.hash.slice(1) as View;
      const next = v in VIEWS ? v : "live";
      const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (e && document.startViewTransition && !calm) document.startViewTransition(() => flushSync(() => setView(next)));
      else setView(next);
      scrollTo(0, 0);
    };
    if (location.hash.slice(1) in VIEWS) go();
    addEventListener("hashchange", go);
    return () => removeEventListener("hashchange", go);
  }, []);

  const waiting = state?.approvals.filter((a) => a.status === "waiting").length ?? 0;
  return (
    <>
      <header className="top">
        <a className="brand" href="#live" aria-label="Dwarpal, go to the live view">
          <Mark />
          <span className="brand-name">Dwarpal</span>
        </a>
        <nav aria-label="Views">
          {(Object.keys(VIEWS) as View[]).map((v) => (
            <a key={v} href={`#${v}`} aria-current={v === view ? "page" : undefined}>
              {VIEWS[v]}
              {v === "live" && waiting > 0 && <b className="count" aria-label={`${waiting} waiting for approval`}>{waiting}</b>}
              {v === "log" && state && !state.verify.ok && <b className="count bad" aria-label="The audit log is broken">!</b>}
            </a>
          ))}
          <a href="/readme">Docs</a>
        </nav>
      </header>
      {lost && <p className="lost" role="alert">Dwarpal is not answering. Start it again in the terminal and this page will reconnect.</p>}
      <main data-view={view}>
        <Live hidden={view !== "live"} state={state} run={run} playing={playing} scene={scene} reload={load} skip={() => { fast.current = true; }} />
        {view === "log" && <Log state={state} reload={load} />}
        {view === "results" && <Results />}
        {view === "connect" && <Connect state={state} />}
      </main>
    </>
  );
}
