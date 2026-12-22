import { Link, NavLink, useLocation } from "react-router";
import type { Me } from "../api";
import { ThemeToggle } from "./ThemeToggle";

type Props = {
  me: Me | null;
  onSignOut: () => void;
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

export function Sidebar({ me, onSignOut, open = false }: Props) {
  const { pathname } = useLocation();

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
        <NavLink to="/rounds" className="nav-link">
          {icon(
            <>
              <path d="M8 7l-5 5 5 5" />
              <path d="M16 7l5 5-5 5" />
              <path d="M13.5 4l-3 16" />
            </>,
          )}
          Repo rounds
        </NavLink>
        <NavLink to="/library" className="nav-link">
          {icon(<path d="M13 2L4 14h7l-1 8 9-12h-7z" />)}
          Skills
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
      <div className="sidebar-foot">
        {me ? (
          <>
            <span className="who">{me.name ? `Signed in as ${me.name}` : "Signed in"}</span>
            <button type="button" className="btn-outlined" onClick={onSignOut}>
              Sign out
            </button>
          </>
        ) : (
          <Link className="btn-outlined" to="/signin" state={{ from: pathname }}>
            Sign in
          </Link>
        )}
      </div>
    </aside>
  );
}
