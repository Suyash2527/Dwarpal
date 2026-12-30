export type Action = "allow" | "hold" | "block";
export interface Label { sources: string[]; origins: string[]; readers: string[] | null; classes: string[] }
export interface Rule { id: string; action: Action; why: string }
export interface Approval { id: string; status: string; tool: string; args: Record<string, string>; why: string; entry: number; agent: string; digest: string; expires: number }
export interface Row { seq: number; body: string; prev: string; hash: string }
export interface Verify { ok: boolean; entries: number; why: string; broken_at?: number; code?: string }
export interface Mail { id: string; from: string; name: string; at: string; subject: string; body: string; signal: number; signal_why: string[]; hidden: string[] }
export interface Tool { name: string; description: string; status: string; effect: string; sha256: string }
export interface Leak { messages: { to: string; classes: string[]; chars: number }[]; new: number }
export interface Scenario { id: string; title: string; request: string; expect: string; strict_only: boolean }
/* eslint-disable-next-line @typescript-eslint/no-explicit-any */
export type Ev = { type: string; n: number } & Record<string, any>;
export interface State {
  mailbox: Mail[]; tools: Tool[]; approvals: Approval[]; passkey: boolean; register: Row[]; verify: Verify; events: Ev[]; leak: Leak; scenarios: Scenario[];
  system: { engine: string; store: string; sandbox: string; hosted: boolean; live: boolean; live_left: number | null; models: Record<string, string>; public_key: string; mcp: { url: string; token: string } | null };
}

export async function get<T>(path: string): Promise<T> {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`The server answered ${r.status}.`);
  return r.json();
}

export async function post<T>(path: string, body: unknown = {}): Promise<T> {
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/json", "x-dwarpal": "1" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `The server answered ${r.status}.`);
  return d;
}

// ------------------------------------------------------------------ passkeys

const un64 = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const to64 = (b: ArrayBuffer | null) =>
  b ? btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") : null;

/* eslint-disable @typescript-eslint/no-explicit-any */
export async function enrolPasskey() {
  const o = await post<any>("/api/passkey/options");
  o.challenge = un64(o.challenge);
  o.user.id = un64(o.user.id);
  o.excludeCredentials = (o.excludeCredentials ?? []).map((c: any) => ({ ...c, id: un64(c.id) }));
  const c = (await navigator.credentials.create({ publicKey: o })) as PublicKeyCredential;
  const r = c.response as AuthenticatorAttestationResponse;
  await post("/api/passkey", {
    id: c.id, rawId: to64(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults(),
    response: { clientDataJSON: to64(r.clientDataJSON), attestationObject: to64(r.attestationObject), transports: r.getTransports?.() ?? [] },
  });
}

export async function approve(id: string) {
  const o = await post<any>(`/api/approvals/${id}/options`);
  o.challenge = un64(o.challenge);
  o.allowCredentials = (o.allowCredentials ?? []).map((c: any) => ({ ...c, id: un64(c.id) }));
  const c = (await navigator.credentials.get({ publicKey: o })) as PublicKeyCredential;
  const r = c.response as AuthenticatorAssertionResponse;
  return post<{ ran: boolean; why: string }>(`/api/approvals/${id}/approve`, {
    id: c.id, rawId: to64(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults(),
    response: { clientDataJSON: to64(r.clientDataJSON), authenticatorData: to64(r.authenticatorData), signature: to64(r.signature), userHandle: to64(r.userHandle) },
  });
}
