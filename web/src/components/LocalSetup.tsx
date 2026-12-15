import { useEffect, useState } from "react";
import { type BridgeHealth, checkBridge, GG_LOGIN_PORT, ggLoginCommand } from "../local";

const POLL_MS = 2000;

/** gg-login's status while `active`, checked every couple of seconds; null until it answers. */
export function useBridge(active: boolean): BridgeHealth | null {
  const [health, setHealth] = useState<BridgeHealth | null>(null);
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let controller: AbortController | null = null;
    const check = async () => {
      controller = new AbortController();
      const found = await checkBridge(controller.signal);
      if (!stopped) setHealth(found);
    };
    void check();
    const timer = setInterval(() => void check(), POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
      controller?.abort();
    };
  }, [active]);
  return active ? health : null;
}

type Cli = "claude" | "codex";

type Props = {
  health: BridgeHealth | null;
  /** The CLI the chosen harness needs: "claude" or "codex". */
  cli?: Cli;
  /** What the CLI is called, for the "not found" line. */
  cliLabel?: string;
};

/** How to install each CLI and sign in to it once. */
const INSTALL: Record<Cli, { label: string; lines: { cmd: string; note?: string }[] }> = {
  claude: {
    label: "Claude Code",
    lines: [
      { cmd: "npm install -g @anthropic-ai/claude-code" },
      { cmd: "claude", note: "sign in when it asks, then quit" },
    ],
  },
  codex: {
    label: "Codex",
    lines: [{ cmd: "npm install -g @openai/codex" }, { cmd: "codex login" }],
  },
};

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {}
  };
  return (
    <button
      type="button"
      className={copied ? "term-copy copied" : "term-copy"}
      aria-label={copied ? "Copied" : label}
      title={copied ? "Copied" : "Copy"}
      onClick={() => void copy()}
    >
      <svg
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        {copied ? (
          <path d="m5 12 5 5 9-10" />
        ) : (
          <>
            <rect x="9" y="9" width="12" height="12" rx="2" />
            <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
          </>
        )}
      </svg>
      <span>{copied ? "Copied" : "Copy"}</span>
    </button>
  );
}

/** Commands as they'd look in a terminal, with one button that copies them all. */
function Terminal({ lines, label }: { lines: { cmd: string; note?: string }[]; label: string }) {
  return (
    <div className="term">
      <pre className="term-body">
        {lines.map((l) => (
          <span key={l.cmd} className="term-line">
            <span className="term-prompt" aria-hidden="true">
              ${" "}
            </span>
            <code>{l.cmd}</code>
            {l.note && <span className="term-note">{`  # ${l.note}`}</span>}
          </span>
        ))}
      </pre>
      <CopyButton text={lines.map((l) => l.cmd).join("\n")} label={label} />
    </div>
  );
}

function Step({
  n,
  title,
  hint,
  children,
}: {
  n: number;
  title: string;
  hint?: string;
  children?: React.ReactNode;
}) {
  return (
    <li className="local-step">
      <span className="local-step-n" aria-hidden="true">
        {n}
      </span>
      <div className="local-step-body">
        <p className="local-step-title">
          {title}
          {hint && <span className="local-step-hint">{hint}</span>}
        </p>
        {children}
      </div>
    </li>
  );
}

/**
 * How to run chats on your own computer: start gg-login, which uses the Claude Code or Codex CLI you are signed in
 * to. Shows, live, whether this page can reach it.
 */
export function LocalSetup({ health, cli, cliLabel }: Props) {
  const [picked, setPicked] = useState<Cli>(cli ?? "claude");
  useEffect(() => {
    if (cli) setPicked(cli);
  }, [cli]);
  // gg-login is running but hasn't been told this site may use it: it asks in its own terminal
  const unapproved = !!health && !health.allowed;
  const missing = !!(health?.allowed && cli && !health.clis?.[cli]?.found);
  const connected = !!health?.allowed && !missing;
  // a CLI reports e.g. "2.1.347 (Claude Code)": the number is enough next to its name
  const version = cli && health?.clis?.[cli]?.version?.match(/\d+(\.\d+)+/)?.[0];
  const name = cliLabel ?? (cli ? INSTALL[cli].label : "");

  return (
    <section className={`local-setup${connected ? " is-connected" : ""}`} aria-label="Run on your computer">
      <header className="local-head">
        <span className="local-icon" aria-hidden="true">
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <rect x="3" y="4" width="18" height="12" rx="2" />
            <path d="M2 20h20" />
          </svg>
        </span>
        <div className="local-head-text">
          <h2>Run locally</h2>
          <p>Chats use your own Claude Code or Codex subscription, on your computer.</p>
        </div>
        <p
          className={`local-badge ${connected ? "ok" : missing || unapproved ? "warn" : "wait"}`}
          role="status"
          aria-live="polite"
        >
          <span className="local-dot" aria-hidden="true" />
          {connected
            ? `Connected${version ? ` · ${name} ${version}` : ""}`
            : missing
              ? `${name} not found`
              : unapproved
                ? "Allow this site in gg-login"
                : "Waiting for gg-login"}
        </p>
      </header>
      {connected ? (
        <p className="local-ready">gg-login is running. Your chats will run on this computer.</p>
      ) : (
        <ol className="local-steps">
          <Step
            n={1}
            title="Install a CLI and sign in"
            hint={missing ? `gg-login can't find ${name}` : undefined}
          >
            {!cli && (
              <fieldset className="segmented local-tabs" aria-label="CLI">
                {(Object.keys(INSTALL) as Cli[]).map((id) => (
                  <button
                    key={id}
                    type="button"
                    className="seg-btn"
                    aria-pressed={picked === id}
                    onClick={() => setPicked(id)}
                  >
                    {INSTALL[id].label}
                  </button>
                ))}
              </fieldset>
            )}
            <Terminal
              lines={INSTALL[picked].lines}
              label={`Copy the ${INSTALL[picked].label} install commands`}
            />
            {missing && <p className="local-fine">Then restart gg-login so it finds it.</p>}
          </Step>
          <Step n={2} title="Start gg-login and keep it running" hint="Needs Node.js 18+">
            <Terminal lines={[{ cmd: ggLoginCommand() }]} label="Copy the gg-login command" />
            {unapproved && (
              <p className="local-fine">
                gg-login is running but hasn't allowed this site yet. Answer <code>y</code> in its terminal,
                or restart it with the command above.
              </p>
            )}
          </Step>
          <Step n={3} title="Allow local network access if your browser asks">
            <p className="local-fine">
              This page talks to gg-login at 127.0.0.1:{GG_LOGIN_PORT}. It connects on its own once gg-login
              is running.
            </p>
          </Step>
        </ol>
      )}
    </section>
  );
}
