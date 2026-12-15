import type { Mode, Skill } from "./api";

export type Where = "server" | "local";

/**
 * What the visitor has typed and chosen in the start page's composer. It is kept for the trip to GitHub sign-in and
 * back, so nobody has to type their task twice because they weren't signed in yet.
 */
export type Draft = {
  task: string;
  skill?: Skill;
  prompt: string;
  mode: Mode;
  harness?: string;
  model?: string;
  /** Where the chat runs: our sandboxes, or the visitor's own computer with gg-login. */
  where?: Where;
  /** What they pressed that needed them signed in, to carry on with once they are. */
  resume?: "find";
};

const DRAFT = "ggskills.draft";
const SIGNING_IN = "ggskills.signing-in";

// Storage can be full or blocked (private modes, policies); a lost draft must never break the page.
function store(key: string, value: string | null) {
  try {
    if (value === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, value);
  } catch {}
}

function read(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

/** Keeps the composer's current state; it comes back only after a trip to sign-in. */
export const keepDraft = (draft: Draft) => store(DRAFT, JSON.stringify(draft));

/** Drops the kept draft, once what it was for has happened. */
export function forgetDraft() {
  store(DRAFT, null);
  store(SIGNING_IN, null);
}

/** Marks that the browser is leaving for sign-in, so the start page restores the draft when it comes back. */
export const markSigningIn = () => store(SIGNING_IN, "1");

/** The draft to restore, if the visitor is back from sign-in; a pure read, safe to call while rendering. */
export function returnedDraft(): Draft | null {
  if (read(SIGNING_IN) !== "1") return null;
  try {
    const d: unknown = JSON.parse(read(DRAFT) ?? "null");
    if (typeof d !== "object" || d === null) return null;
    const { task, prompt, mode } = d as Partial<Draft>;
    if (typeof task !== "string" || typeof prompt !== "string" || (mode !== "test" && mode !== "use"))
      return null;
    return d as Draft;
  } catch {
    return null;
  }
}

/** The return from sign-in has been handled: later visits to the start page begin empty. */
export const forgetReturn = () => store(SIGNING_IN, null);
