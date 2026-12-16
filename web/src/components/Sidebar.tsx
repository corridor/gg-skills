import { useState } from "react";
import { NavLink } from "react-router";
import { type ChatSummary, disconnectChatGPT, GITHUB_LOGIN_URL, type Me } from "../api";
import { ThemeToggle } from "./ThemeToggle";

type Props = {
  me: Me | null;
  chats: ChatSummary[];
  onSignOut: () => void;
  onDisconnect: () => void;
  /** On a phone the sidebar is a drawer; this says whether it is slid in. */
  open?: boolean;
};

const icon = (children: React.ReactNode) => (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {children}
  </svg>
);

export function Sidebar({ me, chats, onSignOut, onDisconnect, open = false }: Props) {
  const [disconnecting, setDisconnecting] = useState(false);
  const [disconnectFailed, setDisconnectFailed] = useState(false);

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
    <aside className={open ? "sidebar open" : "sidebar"} aria-label="Sidebar">
      <div className="brand-row">
        <NavLink to="/" className="brand">
          <span>GG Skills</span>
        </NavLink>
        <ThemeToggle />
      </div>
      <nav aria-label="Main" className="nav">
        <NavLink to="/" end className="nav-link">
          {icon(
            <>
              <path d="M12 8V4" />
              <rect x="4" y="8" width="16" height="12" rx="4" />
              <path d="M9 13v1M15 13v1" />
            </>,
          )}
          Play
        </NavLink>
        <NavLink to="/leaderboard" className="nav-link">
          {icon(
            <>
              <path d="M7 4h10v6a5 5 0 0 1-10 0z" />
              <path d="M7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4M12 15v5M8 20h8" />
            </>,
          )}
          Leaderboard
        </NavLink>
        <NavLink to="/test" className="nav-link">
          {icon(
            <>
              <path d="M12 5v14" />
              <path d="M5 12h14" />
            </>,
          )}
          Test a skill
        </NavLink>
        <NavLink to="/library" className="nav-link">
          {icon(<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" />)}
          Library
        </NavLink>
        <NavLink to="/ratings" className="nav-link">
          {icon(
            <>
              <path d="M4 20V10" />
              <path d="M10 20V4" />
              <path d="M16 20v-7" />
              <path d="M22 20H2" />
            </>,
          )}
          Skill ratings
        </NavLink>
        {me && (
          <NavLink to="/settings" className="nav-link">
            {icon(
              <>
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </>,
            )}
            Settings
          </NavLink>
        )}
      </nav>
      {me && chats.length > 0 && (
        <nav aria-label="Your chats" className="nav history">
          <p className="nav-heading">Your chats</p>
          {chats.map((b) => (
            <NavLink key={b.id} to={`/c/${b.id}`} className="nav-link nav-chat" title={b.title}>
              {b.title}
            </NavLink>
          ))}
        </nav>
      )}
      <div className="sidebar-foot">
        {me ? (
          <>
            <span className="who">Signed in as {me.login}</span>
            {me.chatgpt_connected && (
              <>
                <button type="button" className="btn-outlined" onClick={disconnect} disabled={disconnecting}>
                  Disconnect ChatGPT
                </button>
                {disconnectFailed && (
                  <p className="error" role="alert">
                    Couldn't disconnect ChatGPT. Try again.
                  </p>
                )}
              </>
            )}
            <button type="button" className="btn-outlined" onClick={onSignOut}>
              Sign out
            </button>
          </>
        ) : (
          <a className="btn-outlined btn-github" href={GITHUB_LOGIN_URL}>
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
              <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
            </svg>
            Sign in with GitHub
          </a>
        )}
      </div>
    </aside>
  );
}
