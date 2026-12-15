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

type Props = {
  health: BridgeHealth | null;
  /** The CLI the chosen harness needs: "claude" or "codex". */
  cli?: "claude" | "codex";
  /** What the CLI is called, for the "not found" line. */
  cliLabel?: string;
};

/**
 * How to run chats on your own computer: start gg-login, which uses the Claude Code or Codex CLI you are signed in
 * to. Shows whether this page can reach it.
 */
export function LocalSetup({ health, cli, cliLabel }: Props) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(ggLoginCommand());
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {}
  };
  const missing = health && cli && !health.clis[cli]?.found;
  return (
    <div className="local-setup">
      {health && !missing ? (
        <p className="local-status local-ok" role="status">
          <span aria-hidden="true">●</span> gg-login connected
          {cli && health.clis[cli]?.version ? ` · ${cliLabel ?? cli} ${health.clis[cli].version}` : ""}. Chats
          run on your computer, on your own subscription.
        </p>
      ) : health && missing ? (
        <p className="local-status error" role="status">
          gg-login is running, but it can't find the {cliLabel ?? cli} CLI. Install it, sign in, then restart
          gg-login.
        </p>
      ) : (
        <>
          <ol className="local-steps">
            <li>Install and sign in to the Claude Code CLI (claude) or the Codex CLI (codex).</li>
            <li>
              In a terminal, start gg-login (it needs Node.js 18 or later) and keep it running:
              <span className="local-command">
                <code>{ggLoginCommand()}</code>
                <button type="button" className="pill" onClick={() => void copy()}>
                  {copied ? "Copied" : "Copy"}
                </button>
              </span>
            </li>
            <li>If your browser asks to allow access to devices on your local network, allow it.</li>
          </ol>
          <p className="local-status muted" role="status">
            <span aria-hidden="true">○</span> Waiting for gg-login on 127.0.0.1:{GG_LOGIN_PORT}…
          </p>
        </>
      )}
    </div>
  );
}
