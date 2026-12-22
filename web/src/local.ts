/**
 * gg-login (its own package, github.com/corridor/gg-login): the small program a visitor runs on their own computer
 * so a round's AI uses the Claude Code or Codex they are already signed in to, on their own subscription. It listens
 * on 127.0.0.1 only and answers only sites the visitor approved.
 *
 * This page drives each turn: it claims the turn from GG Skills, hands the run to gg-login, forwards the CLI's output
 * lines to GG Skills as they come, then reports how it ended and the files it left.
 */
import { type Cli, createClient, type Exit, type Health, type RunSpec } from "gg-login/client";
import { version } from "gg-login/package.json";
import { post } from "./api";
import { chatPath } from "./rounds";

export const GG_LOGIN_PORT = 5180;
const gg = createClient({ url: `http://127.0.0.1:${GG_LOGIN_PORT}` });
/** gg-login's program, in the version this page's client is from. It comes from its own repository because the live
 * site is behind a browser check that turns curl away. */
const PROGRAM = `https://raw.githubusercontent.com/corridor/gg-login/v${version}/bin/gg-login.mjs`;
/** How to start gg-login for this site, already allowed to answer it. */
export const ggLoginCommand = (origin = window.location.origin) =>
  `curl -fsSL ${PROGRAM} | node --input-type=module - --allow ${origin}`;

/** gg-login's CLI ids, by GG Skills harness id. */
export const LOCAL_CLI: Record<string, Cli> = { "claude-code": "claude", codex: "codex" };

export type BridgeHealth = Health;

type Claim = { run_id: string; turn: number; run: RunSpec };

/** gg-login's status, or null when it isn't running (or this browser can't reach it). Until the visitor approves
 * this site, it answers with `allowed: false` and asks them in its terminal. */
export const checkBridge = (signal?: AbortSignal): Promise<BridgeHealth | null> => gg.health(signal);

const FLUSH_MS = 300;
const MAX_BATCH = 200;
const HEARTBEAT_MS = 30_000;
/** gg-login lists no more files than this. */
const MAX_LISTED = 100;

/** The text files a run left, and whether that is every file there: null when they can't be read at all. */
async function filesLeft(workspace: string) {
  const files: Record<string, string> = {};
  const listed = await gg.files(workspace);
  let complete = listed.length < MAX_LISTED;
  for (const { path } of listed) {
    const blob = await gg.file(workspace, path);
    if (!blob) {
      complete = false;
      continue;
    }
    try {
      const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        await blob.arrayBuffer(),
      );
      if (!text.includes("\0")) files[path] = text;
    } catch {
      // not text, such as a cache: a round holds only text files
    }
  }
  return listed.length > 0 ? { files, files_complete: complete } : { files: null };
}

/** Runs a claimed turn on gg-login and relays it to GG Skills. True if the turn has to be claimed and run again. */
async function runTurn(chatId: string, claim: Claim, signal: AbortSignal): Promise<boolean> {
  const { run_id, run } = claim;
  let pending: string[] = [];
  let sending: Promise<unknown> = Promise.resolve();
  let lastSent = Date.now();
  const send = () => {
    const lines = pending;
    pending = [];
    lastSent = Date.now();
    // one batch at a time, in order
    sending = sending.then(() => post(chatPath(chatId, "lines"), { run_id, lines }));
    return sending;
  };
  const timer = setInterval(() => {
    if (pending.length || Date.now() - lastSent >= HEARTBEAT_MS) void send().catch(() => {});
  }, FLUSH_MS);

  let exit: Exit;
  try {
    exit = await gg.run(run, {
      signal,
      onLine: (line) => {
        pending.push(line);
        if (pending.length >= MAX_BATCH) void send().catch(() => {});
      },
    });
  } finally {
    clearInterval(timer);
  }
  if (signal.aborted) return false; // stopped: nothing to report
  await send();
  const ran = exit.error !== "workspace_gone" && exit.error !== "cli_missing";
  const left = ran ? await filesLeft(run.workspace).catch(() => ({ files: null })) : { files: null };
  const { again } = await post<{ again: boolean }>(chatPath(chatId, "done"), {
    run_id,
    exit_code: exit.exit_code,
    error: exit.error === "not_allowed" || exit.error === "busy" ? "failed" : exit.error,
    version: exit.version ?? null,
    message: exit.message ?? null,
    ...left,
  });
  return again;
}

// A turn is claimed once per page load: claiming it again means it was cut off. Runs belong to the page, not to a
// component, so they go on while the visitor looks at other pages, and React running an effect twice can't
// start or cut off one.
const started = new Set<string>();
const active = new Map<string, AbortController>();

/**
 * Claims the chat's current turn and runs it on gg-login, once per turn. Resolves when it has been reported; rejects
 * with the ApiError of a step GG Skills refused (for instance 409 "interrupted" after a reload mid-turn).
 */
export async function startLocalTurn(chatId: string, turn: number): Promise<void> {
  const key = `${chatId}:${turn}`;
  if (started.has(key)) return;
  started.add(key);
  const controller = new AbortController();
  active.set(chatId, controller);
  try {
    let again = true;
    while (again && !controller.signal.aborted) {
      again = await runTurn(chatId, await post<Claim>(chatPath(chatId, "claim")), controller.signal);
    }
  } finally {
    if (active.get(chatId) === controller) active.delete(chatId);
  }
}

/** Stops the chat's run on gg-login, once the visitor has stopped the turn; gg-login stops the CLI. */
export function stopLocalTurn(chatId: string) {
  active.get(chatId)?.abort();
  active.delete(chatId);
}
