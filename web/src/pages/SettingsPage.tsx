import { type ReactNode, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { type AdminSpend, disconnectChatGPT, getAdminSpend, getUsage, type Spend, type Usage } from "../api";
import { NameForm } from "../components/SignInCard";

const nf = new Intl.NumberFormat("en-US");
// Four decimals: these are metered API costs, and a short chat shouldn't read as $0.00.
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
});
const usdCap = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
});
const tokens = (s: Spend) => s.input_tokens + s.cache_read_tokens + s.output_tokens;
const resetTime = (iso: string) =>
  new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

type Load<T> = { state: "loading" } | { state: "failed" } | { state: "ready"; data: T };

function useLoad<T>(fetcher: (() => Promise<T>) | null): Load<T> {
  const [load, setLoad] = useState<Load<T>>({ state: "loading" });
  useEffect(() => {
    if (!fetcher) return;
    let live = true;
    fetcher()
      .then((data) => live && setLoad({ state: "ready", data }))
      .catch(() => live && setLoad({ state: "failed" }));
    return () => {
      live = false;
    };
  }, [fetcher]);
  return load;
}

function Section({
  id,
  title,
  hint,
  children,
}: {
  id: string;
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <section className="settings-card" aria-labelledby={id}>
      <header className="settings-card-head">
        <h2 id={id}>{title}</h2>
        {hint && <p className="muted">{hint}</p>}
      </header>
      {children}
    </section>
  );
}

function Status<T>({
  load,
  what,
  children,
}: {
  load: Load<T>;
  what: string;
  children: (data: T) => ReactNode;
}) {
  if (load.state === "loading") return <p className="muted">Loading…</p>;
  if (load.state === "failed")
    return (
      <p className="error" role="alert">
        Couldn't load {what}. Refresh to try again.
      </p>
    );
  return <>{children(load.data)}</>;
}

function SpendCards({ windows }: { windows: [string, Spend][] }) {
  return (
    <dl className="usage-stats">
      {windows.map(([label, s]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{usd.format(s.cost_usd)}</dd>
          <dd className="muted">{nf.format(tokens(s))} tokens</dd>
        </div>
      ))}
    </dl>
  );
}

function Meter({ label, used }: { label: string; used: number }) {
  const pct = Math.round(used * 100);
  return (
    <div
      className={`meter${used >= 0.8 ? " meter-warn" : ""}`}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
    >
      <span style={{ width: `${Math.min(100, used * 100)}%` }} />
    </div>
  );
}

function ModelTable({ label, rows }: { label: string; rows: (Spend & { model: string })[] }) {
  if (rows.length === 0) return <p className="muted">No spending yet.</p>;
  return (
    <div className="board-scroll">
      <table className="usage-table" aria-label={label}>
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
          {rows.map((m) => (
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
  );
}

function SiteSpending({ site }: { site: AdminSpend }) {
  const used = site.ceiling_usd > 0 ? site.today.cost_usd / site.ceiling_usd : 1;
  return (
    <>
      <div className="usage-meter">
        <div className="usage-row">
          <span>
            <strong className="big-number">{usd.format(site.today.cost_usd)}</strong>{" "}
            <span className="muted">today</span>
          </span>
          <span className="muted">of {usdCap.format(site.ceiling_usd)} daily cap</span>
        </div>
        <Meter label="Daily cap used" used={used} />
        <p className="muted">
          New chats pause for everyone at the cap. Resets at {resetTime(site.resets_at)}.
        </p>
      </div>
      <SpendCards
        windows={[
          ["This month", site.this_month],
          ["All time", site.all_time],
        ]}
      />
      <h3>Skill finder</h3>
      <SpendCards
        windows={[
          ["Today", site.finder.today],
          ["This month", site.finder.this_month],
          ["All time", site.finder.all_time],
        ]}
      />
      <h3>Chats by model, all time</h3>
      <ModelTable label="Site spending by model" rows={site.by_model} />
      <h3>Top visitors this month</h3>
      {site.top_users.length === 0 ? (
        <p className="muted">No spending this month.</p>
      ) : (
        <div className="board-scroll">
          <table className="usage-table" aria-label="Top visitors this month">
            <thead>
              <tr>
                <th scope="col">Visitor</th>
                <th scope="col" className="num-right">
                  Chats
                </th>
                <th scope="col" className="num-right">
                  Tokens
                </th>
                <th scope="col" className="num-right">
                  Cost
                </th>
              </tr>
            </thead>
            <tbody>
              {site.top_users.map((u, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: two people can have one name
                <tr key={i}>
                  <td>{u.name}</td>
                  <td className="num-right">{nf.format(u.chats)}</td>
                  <td className="num-right">{nf.format(tokens(u))}</td>
                  <td className="num-right">{usd.format(u.cost_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function SettingsPage() {
  const { me, signOut, onDisconnect, refreshMe } = useOutletContext<ShellContext>();
  const usage = useLoad<Usage>(me ? getUsage : null);
  const site = useLoad<AdminSpend>(me?.is_admin ? getAdminSpend : null);
  const [disconnecting, setDisconnecting] = useState(false);
  const [disconnectFailed, setDisconnectFailed] = useState(false);
  const [renaming, setRenaming] = useState(false);

  if (!me) {
    return (
      <div className="settings">
        <h1>Settings</h1>
        <p className="muted">Sign in to see your usage and account.</p>
        <Link className="btn-outlined settings-signin" to="/signin" state={{ from: "/settings" }}>
          Sign in
        </Link>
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

      <Section id="account-heading" title="Account">
        <div className="settings-row">
          <span className="account-id">
            {me.github_login ? (
              <img
                className="avatar"
                src={`https://github.com/${encodeURIComponent(me.github_login)}.png?size=80`}
                alt=""
              />
            ) : (
              <span className="avatar avatar-letter" aria-hidden="true">
                {me.name?.[0].toUpperCase() ?? "?"}
              </span>
            )}
            <span>
              <strong>{me.name ?? "No name yet"}</strong>
              {me.github_login && (
                <span className="muted">
                  {" "}
                  · {me.github_login === me.name ? "GitHub" : `${me.github_login} on GitHub`}
                </span>
              )}
            </span>
            {me.is_admin && <span className="badge">Admin</span>}
          </span>
          <span className="settings-buttons">
            <button type="button" className="btn-outlined" onClick={() => setRenaming(!renaming)}>
              {renaming ? "Cancel" : "Change name"}
            </button>
            <button type="button" className="btn-outlined" onClick={signOut}>
              Sign out
            </button>
          </span>
        </div>
        {renaming && (
          <NameForm
            button="btn-primary settings-save"
            initial={me.name ?? ""}
            onSaved={() => {
              setRenaming(false);
              refreshMe();
            }}
          />
        )}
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
      </Section>

      {me.is_admin ? (
        <Section
          id="mine-heading"
          title="Your spending"
          hint="Your own chats. Tokens are metered exactly; cost is tokens × each model's list price."
        >
          <Status load={usage} what="your spending">
            {(u) =>
              u.limited ? (
                <p className="muted">Your admin access is still being set up. Sign out and in again.</p>
              ) : (
                <>
                  <SpendCards
                    windows={[
                      ["Today", u.today],
                      ["This month", u.this_month],
                      ["All time", u.all_time],
                    ]}
                  />
                  <ModelTable label="Your spending by model" rows={u.by_model} />
                </>
              )
            }
          </Status>
        </Section>
      ) : (
        <Section id="usage-heading" title="Daily limit">
          <Status load={usage} what="your usage">
            {(u) =>
              u.limited ? (
                <div className="usage-meter">
                  <div className="usage-row">
                    <span>Used today</span>
                    <span className="muted">{Math.round(u.used * 100)}%</span>
                  </div>
                  <Meter label="Daily limit used" used={u.used} />
                  <p className="muted">Resets at {resetTime(u.resets_at)}</p>
                </div>
              ) : (
                <p className="muted">No limit on your account.</p>
              )
            }
          </Status>
        </Section>
      )}

      {me.is_admin && (
        <Section
          id="site-heading"
          title="Site spending"
          hint="Everyone's chats billed to Corridor. Admins only."
        >
          <Status load={site} what="site spending">
            {(s) => <SiteSpending site={s} />}
          </Status>
        </Section>
      )}
    </div>
  );
}
