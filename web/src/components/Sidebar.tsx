import { useState } from "react";
import { NavLink } from "react-router";
import { type ChatSummary, disconnectChatGPT, GITHUB_LOGIN_URL, type Me } from "../api";
import { ThemeToggle } from "./ThemeToggle";

type Props = {
  me: Me | null;
  chats: ChatSummary[];
  onSignOut: () => void;
  onDisconnect: () => void;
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

export function Sidebar({ me, chats, onSignOut, onDisconnect }: Props) {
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
    <aside className="sidebar" aria-label="Sidebar">
      <div className="brand-row">
        <NavLink to="/" className="brand">
          <span>GG Playground</span>
        </NavLink>
        <ThemeToggle />
      </div>
      <nav aria-label="Main" className="nav">
        <NavLink to="/" end className="nav-link">
          {icon(
            <>
              <path d="M12 5v14" />
              <path d="M5 12h14" />
            </>,
          )}
          New chat
        </NavLink>
        <NavLink to="/library" className="nav-link">
          {icon(<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" />)}
          Library
        </NavLink>
        <NavLink to="/leaderboard" className="nav-link">
          {icon(
            <>
              <path d="M4 20V10" />
              <path d="M10 20V4" />
              <path d="M16 20v-7" />
              <path d="M22 20H2" />
            </>,
          )}
          Leaderboard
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
          <a className="btn-outlined" href={GITHUB_LOGIN_URL}>
            Sign in with GitHub
          </a>
        )}
        <span className="fine">
          Open source by Corridor · <a href="https://github.com/corridor/gg-skills">GitHub</a>
        </span>
      </div>
    </aside>
  );
}
