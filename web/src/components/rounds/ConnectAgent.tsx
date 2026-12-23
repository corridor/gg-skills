import type { Cli } from "gg-login/client";
import { Fragment, useEffect, useState } from "react";
import type { Harness } from "../../api";
import { type BridgeHealth, checkBridge, ggLoginCommand, LOCAL_CLI } from "../../local";

const POLL_MS = 2000;

/** gg-login's status, checked every couple of seconds while `active`: undefined until the first check, then null
 * when it can't be reached. */
export function useBridge(active: boolean): BridgeHealth | null | undefined {
  const [health, setHealth] = useState<BridgeHealth | null>();
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const check = async () => {
      const found = await checkBridge(controller.signal);
      if (!controller.signal.aborted) setHealth(found);
    };
    void check();
    const timer = setInterval(() => void check(), POLL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [active]);
  return health;
}

/** How to install each CLI and sign in to it once. */
const INSTALL: Record<Cli, { cmd: string; note?: string }[]> = {
  claude: [
    { cmd: "npm install -g @anthropic-ai/claude-code" },
    { cmd: "claude", note: "sign in when it asks, then quit" },
  ],
  codex: [{ cmd: "npm install -g @openai/codex" }, { cmd: "codex login" }],
};

/** Commands as they'd look in a terminal, with one button that copies them all. */
function Terminal({ lines, label }: { lines: { cmd: string; note?: string }[]; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(lines.map((l) => l.cmd).join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // no clipboard here: the commands can still be selected
    }
  };
  return (
    <div className="term">
      <pre>
        {lines.map((l) => (
          <span key={l.cmd} className="term-line">
            <code>
              {/* a line breaks between words, never inside a flag */}
              {l.cmd.split(" ").map((word, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: a command's words never move
                <Fragment key={i}>
                  {i > 0 && " "}
                  <span>{word}</span>
                </Fragment>
              ))}
            </code>
            {l.note && <span className="term-note">{`  # ${l.note}`}</span>}
          </span>
        ))}
      </pre>
      <button type="button" className="term-copy" aria-label={label} onClick={() => void copy()}>
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

/** Which of the visitor's CLIs the AI can run on right now, and the way to add the other. */
export function ConnectionStatus({
  connected,
  missing,
  open,
  onSetup,
}: {
  connected: Harness[];
  missing: Harness[];
  /** Whether a setup the visitor asked for is on show. */
  open: boolean;
  onSetup: (harness: Harness | null) => void;
}) {
  return (
    <div className="ag-status">
      <p className={connected.length > 0 ? "on" : undefined} role="status">
        <span aria-hidden="true" />
        {connected.length > 0
          ? `${connected.map((h) => h.label).join(" and ")} connected`
          : "No AI connected"}
      </p>
      {connected.length > 0 &&
        missing.map((h) => (
          <button key={h.id} type="button" aria-expanded={open} onClick={() => onSetup(open ? null : h)}>
            {open ? "Close" : `Connect ${h.label}`}
          </button>
        ))}
    </div>
  );
}

type Props = {
  health: BridgeHealth | null;
  /** The ones that aren't connected. */
  harnesses: Harness[];
  /** The one being set up. */
  harness: Harness;
  onHarness: (harness: Harness) => void;
};

/** How to let the round's AI run on this computer, and whether this page can reach gg-login yet. */
export function ConnectAgent({ health, harnesses, harness, onHarness }: Props) {
  const cli = LOCAL_CLI[harness.id];
  const missing = health?.allowed === true;
  const names = harnesses.map((h) => h.label).join(" or ");
  const status = missing
    ? health.clis?.[cli]?.found
      ? `${harness.label} didn't list its models. Update it and gg-login.`
      : `gg-login can't find ${harness.label}`
    : health
      ? "Allow this site in gg-login"
      : "Waiting for gg-login";
  return (
    <section className="connect" aria-labelledby="connect-title">
      <h2 id="connect-title">Connect your {names}</h2>
      <p>The AI runs on this computer, on your own subscription.</p>
      {harnesses.length > 1 && (
        <fieldset className="connect-pick" aria-label="AI">
          {harnesses.map((h) => (
            <button key={h.id} type="button" aria-pressed={h.id === harness.id} onClick={() => onHarness(h)}>
              {h.label}
            </button>
          ))}
        </fieldset>
      )}
      <ol>
        <li>
          <h3>Install {harness.label} and sign in, if you haven't</h3>
          <Terminal lines={INSTALL[cli]} label={`Copy the ${harness.label} install commands`} />
        </li>
        <li>
          <h3>{missing ? "Restart gg-login" : "Start gg-login and keep it running"}</h3>
          <Terminal lines={[{ cmd: ggLoginCommand() }]} label="Copy the gg-login command" />
          <p>It needs Node.js 18 or later. If your browser asks to reach your local network, allow it.</p>
        </li>
      </ol>
      <p className={health ? "connect-status warn" : "connect-status"} role="status">
        <span aria-hidden="true" />
        {status}
      </p>
    </section>
  );
}
