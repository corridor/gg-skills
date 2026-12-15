/**
 * gg-login: the small program a visitor runs on their own computer (`npx gg-login`) so chats use the Claude Code
 * and Codex CLIs they are already signed in to, on their own subscription. It listens on 127.0.0.1 only.
 *
 * This page drives each turn: it claims the turn from GG Skills, hands each side's run to gg-login, forwards the
 * CLI's output lines to GG Skills as they come, then uploads the files the side made and reports how it ended.
 */
import { ApiError, type Side } from "./api";

export const GG_LOGIN_PORT = 5180;
export const GG_LOGIN_URL = `http://127.0.0.1:${GG_LOGIN_PORT}`;
/** How to start gg-login: downloaded from this site itself (once it is on npm, `npx gg-login` works too). */
export const ggLoginCommand = (origin = window.location.origin) =>
  `curl -fsSL ${origin}/gg-login.mjs | node --input-type=module`;

/** gg-login's CLI ids, by GG Skills harness id. */
export const LOCAL_CLI: Record<string, "claude" | "codex"> = { "claude-code": "claude", codex: "codex" };

export type BridgeHealth = {
  ok: true;
  name: "gg-login";
  version: string;
  clis: Record<"claude" | "codex", { found: boolean; version?: string }>;
};

type RunSpec = {
  side: Side;
  workspace: string;
  cli: "claude" | "codex";
  model: string;
  prompt: string;
  resume?: string;
  skill?: { name: string; files: Record<string, string> } | null;
};
type Claim = { run_id: string; turn: number; timeout_s: number; runs: RunSpec[] };
type Exit = {
  type: "exit";
  exit_code: number | null;
  error: string | null;
  version?: string;
  message?: string;
};

/** gg-login's status, or null when it isn't running (or this browser can't reach it). */
export async function checkBridge(signal?: AbortSignal): Promise<BridgeHealth | null> {
  try {
    const res = await fetch(`${GG_LOGIN_URL}/health`, { signal, cache: "no-store" });
    if (!res.ok) return null;
    const body = (await res.json()) as Partial<BridgeHealth>;
    return body.ok && body.name === "gg-login" ? (body as BridgeHealth) : null;
  } catch {
    return null;
  }
}

async function api<T>(path: string, init: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  const text = await res.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : undefined;
  } catch {
    body = text;
  }
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

const json = (data: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json", Accept: "application/json" },
  body: JSON.stringify(data),
});

const base = (chatId: string) => `/api/chats/${encodeURIComponent(chatId)}/local`;

const FLUSH_MS = 300;
const MAX_BATCH = 200;
const HEARTBEAT_MS = 30_000;

/** Runs one side on gg-login and relays it to GG Skills. Never throws: a failure is reported as the side's end. */
async function runSide(chatId: string, claim: Claim, spec: RunSpec, signal: AbortSignal): Promise<void> {
  const { run_id } = claim;
  const side = spec.side;
  let pending: string[] = [];
  let sending: Promise<unknown> = Promise.resolve();
  let lastSent = Date.now();
  const send = () => {
    const lines = pending;
    pending = [];
    lastSent = Date.now();
    // one batch at a time, in order
    sending = sending.then(() => api(`${base(chatId)}/${side}/lines`, json({ run_id, lines })));
    return sending;
  };
  const timer = setInterval(() => {
    if (pending.length || Date.now() - lastSent >= HEARTBEAT_MS) void send().catch(() => {});
  }, FLUSH_MS);

  let exit: Exit = { type: "exit", exit_code: null, error: "failed", message: "Lost contact with gg-login." };
  try {
    const res = await fetch(`${GG_LOGIN_URL}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...spec, timeout_s: claim.timeout_s }),
      signal,
    });
    if (!res.ok || !res.body) throw new Error(`gg-login answered ${res.status}`);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let nl = buffer.indexOf("\n");
      while (nl >= 0) {
        const raw = buffer.slice(0, nl);
        buffer = buffer.slice(nl + 1);
        nl = buffer.indexOf("\n");
        if (!raw.trim()) continue;
        const msg = JSON.parse(raw) as { type: string; line?: string };
        if (msg.type === "line" && typeof msg.line === "string") {
          pending.push(msg.line);
          if (pending.length >= MAX_BATCH) void send().catch(() => {});
        } else if (msg.type === "exit") {
          exit = msg as unknown as Exit;
        }
      }
    }
  } catch {
    if (signal.aborted) return; // the chat was stopped or the page left: nothing more to report
  } finally {
    clearInterval(timer);
  }
  try {
    await send();
    await uploadFiles(chatId, run_id, spec);
  } catch (e) {
    // the run is over on GG Skills' side (stopped, or cut off): nothing more to report
    if (e instanceof ApiError && e.status === 409) return;
  }
  try {
    await api(
      `${base(chatId)}/${side}/done`,
      json({
        run_id,
        exit_code: exit.exit_code,
        error: exit.error,
        version: exit.version ?? null,
        message: exit.message ?? null,
      }),
    );
  } catch {
    // the sweep ends the turn if this never lands
  }
}

async function uploadFiles(chatId: string, runId: string, spec: RunSpec) {
  const q = `workspace=${encodeURIComponent(spec.workspace)}`;
  const listed = await fetch(`${GG_LOGIN_URL}/files?${q}`, { cache: "no-store" });
  if (!listed.ok) return;
  const { files } = (await listed.json()) as { files: { path: string; size: number }[] };
  for (const f of files) {
    const res = await fetch(`${GG_LOGIN_URL}/file?${q}&path=${encodeURIComponent(f.path)}`, {
      cache: "no-store",
    });
    if (!res.ok) continue;
    const data = await res.blob();
    const path = f.path.split("/").map(encodeURIComponent).join("/");
    try {
      await api(`${base(chatId)}/${spec.side}/files/${path}?run_id=${encodeURIComponent(runId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: data,
      });
    } catch (e) {
      // a file over the caps is skipped, as a server sandbox skips it; a finished run stops the upload
      if (e instanceof ApiError && e.status === 409) throw e;
    }
  }
}

// A turn is claimed once per page load: claiming it again means it was cut off. Runs belong to the page, not to a
// component, so they go on while the visitor looks at other pages, and React running an effect twice can't
// start or cut off one.
const started = new Set<string>();
const active = new Map<string, AbortController>();

/**
 * Claims the chat's current turn and runs it on gg-login, once per turn. Resolves when every side has reported;
 * rejects with the claim's ApiError (for instance 409 "interrupted" after a reload mid-turn).
 */
export async function startLocalTurn(chatId: string, turn: number): Promise<void> {
  const key = `${chatId}:${turn}`;
  if (started.has(key)) return;
  started.add(key);
  const controller = new AbortController();
  active.set(chatId, controller);
  try {
    const claim = await api<Claim>(`${base(chatId)}/claim`, {
      method: "POST",
      headers: { Accept: "application/json" },
    });
    await Promise.all(claim.runs.map((spec) => runSide(chatId, claim, spec, controller.signal)));
  } finally {
    if (active.get(chatId) === controller) active.delete(chatId);
  }
}

/** Stops the chat's run on gg-login (its owner stopped the chat); gg-login stops the CLIs. */
export function stopLocalTurn(chatId: string) {
  active.get(chatId)?.abort();
  active.delete(chatId);
}

export const isLocalTurnActive = (chatId: string) => active.has(chatId);
