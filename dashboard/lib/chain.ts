import type { Row } from "./api";

export async function sha256(text: string) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Recompute the chain here, in the browser. Returns the first entry that does not fit, or null. */
export async function walk(rows: Row[], seen: (seq: number, ok: boolean) => Promise<void>) {
  let prev = rows[0]?.seq === 1 ? "0".repeat(64) : rows[0]?.prev;
  let seq = rows[0]?.seq ?? 1;
  for (const r of rows) {
    const ok = r.seq === seq && r.prev === prev && (await sha256(prev + "\n" + r.body)) === r.hash;
    await seen(r.seq, ok);
    if (!ok) return r.seq;
    prev = r.hash;
    seq++;
  }
  return null;
}
