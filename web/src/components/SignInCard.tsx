import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import {
  ApiError,
  enterCode,
  GITHUB_LOGIN_URL,
  GOOGLE_LOGIN_URL,
  getSignInMethods,
  type SignInMethods,
  sendCode,
  setName,
} from "../api";

const CODE_DIGITS = 6;
const MAX_NAME_CHARS = 24;
const ALL: SignInMethods = { google: true, github: true, email: true };

const PROBLEMS: Record<string, string> = {
  invalid_email: "Check the email address.",
  too_many_codes: "Too many codes for now. Try again in an hour.",
  email_unavailable: "Couldn't send the email. Try again.",
  wrong_code: "That code doesn't match.",
  code_expired: "That code no longer works. Get a new one.",
  invalid_name: `Use up to ${MAX_NAME_CHARS} letters or numbers.`,
};
const problemOf = (e: unknown) =>
  (e instanceof ApiError && e.code && PROBLEMS[e.code]) || "Something went wrong. Try again.";

const GoogleMark = () => (
  <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
    <path
      fill="#4285F4"
      d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62z"
    />
    <path
      fill="#34A853"
      d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18z"
    />
    <path fill="#FBBC05" d="M3.97 10.72a5.4 5.4 0 0 1 0-3.44V4.95H.96a9 9 0 0 0 0 8.1l3.01-2.33z" />
    <path
      fill="#EA4335"
      d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.59A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58z"
    />
  </svg>
);

const GitHubMark = () => (
  <svg width="18" height="18" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
  </svg>
);

const Problem = ({ children }: { children: ReactNode }) => (
  <p className="signin-problem" role="alert">
    {children}
  </p>
);

/** Google, GitHub, or an email address. */
function Ways({ onSent }: { onSent: (email: string, localCode?: string) => void }) {
  const [methods, setMethods] = useState<SignInMethods | null>(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    getSignInMethods()
      .then(setMethods)
      .catch(() => setMethods({ google: false, github: true, email: false }));
  }, []);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      const { local_code } = await sendCode(email);
      onSent(email.trim(), local_code);
    } catch (err) {
      setProblem(problemOf(err));
      setBusy(false);
    }
  };

  // until the answer is in, the room is kept and nothing shows, so the page doesn't jump
  const { google, github, email: byEmail } = methods ?? ALL;
  return (
    <div className="signin-ways" style={methods ? undefined : { visibility: "hidden" }}>
      {google && (
        <a className="game-btn game-btn-plain" href={GOOGLE_LOGIN_URL}>
          <GoogleMark /> Continue with Google
        </a>
      )}
      {github && (
        <a className="game-btn game-btn-plain" href={GITHUB_LOGIN_URL}>
          <GitHubMark /> Continue with GitHub
        </a>
      )}
      {byEmail && (
        <>
          {(google || github) && <p className="signin-or">or</p>}
          <form className="signin-line" onSubmit={send}>
            <input
              type="email"
              name="email"
              autoComplete="email"
              required
              placeholder="Your email"
              aria-label="Your email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <button type="submit" className="game-btn" disabled={busy}>
              {busy ? "Sending…" : "Get a code"}
            </button>
          </form>
        </>
      )}
      {problem && <Problem>{problem}</Problem>}
    </div>
  );
}

/** The code from the email. It goes off by itself once all its digits are in. */
function Code({
  email,
  localCode,
  onSignedIn,
  onBack,
}: {
  email: string;
  localCode?: string;
  onSignedIn: () => void;
  onBack: () => void;
}) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  useEffect(() => input.current?.focus(), []);

  const change = async (typed: string) => {
    const digits = typed.replace(/\D/g, "").slice(0, CODE_DIGITS);
    setCode(digits);
    setProblem(null);
    if (digits.length < CODE_DIGITS) return;
    setBusy(true);
    try {
      await enterCode(digits);
      onSignedIn();
    } catch (err) {
      setProblem(problemOf(err));
      setCode("");
      setBusy(false);
    }
  };
  useEffect(() => {
    if (problem) input.current?.focus();
  }, [problem]);

  return (
    <div className="signin-ways">
      <label htmlFor={id}>
        Enter the code sent to <b>{email}</b>
      </label>
      <input
        id={id}
        ref={input}
        className="signin-code"
        inputMode="numeric"
        autoComplete="one-time-code"
        placeholder="000000"
        value={code}
        disabled={busy}
        onChange={(e) => void change(e.target.value)}
      />
      {localCode && (
        <p className="signin-local">On this computer no email is sent. The code is {localCode}.</p>
      )}
      {problem && <Problem>{problem}</Problem>}
      <button type="button" className="signin-back" onClick={onBack}>
        Use another way or get a new code
      </button>
    </div>
  );
}

/** What the leaderboard calls the player. */
export function NameForm({
  initial,
  onSaved,
  button = "game-btn",
}: {
  initial: string;
  onSaved: () => void;
  button?: string;
}) {
  const [name, change] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await setName(name);
      onSaved();
    } catch (err) {
      setProblem(problemOf(err));
    }
    setBusy(false);
  };
  return (
    <form className="signin-line" onSubmit={save}>
      <input
        ref={input}
        name="nickname"
        autoComplete="nickname"
        required
        maxLength={MAX_NAME_CHARS}
        placeholder="Your name"
        aria-label="Your name"
        value={name}
        onChange={(e) => change(e.target.value)}
      />
      <button type="submit" className={button} disabled={busy}>
        Save
      </button>
      {problem && <Problem>{problem}</Problem>}
    </form>
  );
}

/**
 * Signing in, for a new visitor and a returning one alike: pick a way, type the code if it's by email, and choose a
 * name the first time. `onChange` runs after each step that changed the account.
 */
export function SignInCard({ title, why, onChange }: { title: string; why?: string; onChange?: () => void }) {
  const { me, refreshMe } = useOutletContext<ShellContext>();
  const [sent, setSent] = useState<{ email: string; localCode?: string } | null>(null);
  const changed = () => {
    refreshMe();
    onChange?.();
  };
  return (
    <section className="signin" aria-label="Sign in">
      <h2>{me ? "What's your name?" : title}</h2>
      {me ? (
        <NameForm initial={me.suggested_name ?? ""} onSaved={changed} />
      ) : sent ? (
        <Code {...sent} onSignedIn={changed} onBack={() => setSent(null)} />
      ) : (
        <>
          {why && <p>{why}</p>}
          <Ways onSent={(email, localCode) => setSent({ email, localCode })} />
        </>
      )}
    </section>
  );
}
