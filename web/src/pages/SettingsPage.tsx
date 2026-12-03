import { useEffect, useState } from "react";
import { useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { disconnectChatGPT, GITHUB_LOGIN_URL, getUsage, type Spend, type Usage } from "../api";

const nf = new Intl.NumberFormat();
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
});
const tokens = (s: Spend) => s.input_tokens + s.cache_read_tokens + s.output_tokens;
const resetTime = (iso: string) =>
  new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

export function SettingsPage() {
  const { me, signOut, onDisconnect } = useOutletContext<ShellContext>();
  const [usage, setUsage] = useState<Usage | null>(null);
  const [failed, setFailed] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [disconnectFailed, setDisconnectFailed] = useState(false);

  useEffect(() => {
    if (!me) return;
    getUsage()
      .then(setUsage)
      .catch(() => setFailed(true));
  }, [me]);

  if (!me) {
    return (
      <div className="settings">
        <h1>Settings</h1>
        <a className="btn-outlined settings-signin" href={GITHUB_LOGIN_URL}>
          Sign in with GitHub
        </a>
      </div>
    );
  }

  const disconnect = async () => {
    setDisconnecting(true);
    setDisconnectFailed(false);
    try {
      await disconnectChatGPT();
      onDisconnect();
    } catch {
      setDisconnectFailed(true);
    } finally {
      setDisconnecting(false);
    }
  };

  return (
    <div className="settings">
      <h1>Settings</h1>

      <section className="settings-section" aria-labelledby="usage-heading">
        <h2 id="usage-heading">Usage</h2>
        {failed && (
          <p className="error" role="alert">
            Couldn't load your usage.
          </p>
        )}
        {!usage && !failed && <p className="muted">Loading…</p>}
        {usage?.limited && (
          <div className="usage-meter">
            <div className="usage-row">
              <span>Daily limit</span>
              <span className="muted">{Math.round(usage.used * 100)}% used</span>
            </div>
            <div
              className="meter"
              role="progressbar"
              aria-label="Daily limit used"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(usage.used * 100)}
            >
              <span style={{ width: `${Math.min(100, usage.used * 100)}%` }} />
            </div>
            <p className="muted">Resets at {resetTime(usage.resets_at)}</p>
          </div>
        )}
        {usage && !usage.limited && (
          <>
            <p className="muted">No limit on your account.</p>
            <dl className="usage-stats">
              <div>
                <dt>Today</dt>
                <dd>{usd.format(usage.today.cost_usd)}</dd>
                <dd className="muted">{nf.format(tokens(usage.today))} tokens</dd>
              </div>
              <div>
                <dt>All time</dt>
                <dd>{usd.format(usage.all_time.cost_usd)}</dd>
                <dd className="muted">{nf.format(tokens(usage.all_time))} tokens</dd>
              </div>
            </dl>
            {usage.by_model.length > 0 && (
              <div className="board-scroll">
                <table className="usage-table" aria-label="Usage by model">
                  <thead>
                    <tr>
                      <th scope="col">Model</th>
                      <th scope="col" className="num-right">
                        Input
                      </th>
                      <th scope="col" className="num-right">
                        Cached
                      </th>
                      <th scope="col" className="num-right">
                        Output
                      </th>
                      <th scope="col" className="num-right">
                        Cost
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {usage.by_model.map((m) => (
                      <tr key={m.model}>
                        <td>{m.model}</td>
                        <td className="num-right">{nf.format(m.input_tokens)}</td>
                        <td className="num-right">{nf.format(m.cache_read_tokens)}</td>
                        <td className="num-right">{nf.format(m.output_tokens)}</td>
                        <td className="num-right">{usd.format(m.cost_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </section>

      <section className="settings-section" aria-labelledby="account-heading">
        <h2 id="account-heading">Account</h2>
        <div className="settings-row">
          <span>
            Signed in as <strong>{me.login}</strong>
          </span>
          <button type="button" className="btn-outlined" onClick={signOut}>
            Sign out
          </button>
        </div>
        {me.chatgpt_connected && (
          <div className="settings-row">
            <span>ChatGPT connected</span>
            <button type="button" className="btn-outlined" onClick={disconnect} disabled={disconnecting}>
              Disconnect
            </button>
          </div>
        )}
        {disconnectFailed && (
          <p className="error" role="alert">
            Couldn't disconnect ChatGPT. Try again.
          </p>
        )}
      </section>
    </div>
  );
}
