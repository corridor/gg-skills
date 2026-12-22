import { Link, NavLink } from "react-router";
import type { Me } from "../api";
import { ThemeToggle } from "./ThemeToggle";

/** The menu across the top of a wide page, in place of the sidebar. A phone keeps its own bar and drawer. */
export function TopBar({
  me,
  meReady,
  onSignOut,
}: {
  me: Me | null;
  meReady: boolean;
  onSignOut: () => void;
}) {
  return (
    <header className="topbar">
      <Link to="/" className="topbar-brand">
        GG Skills
      </Link>
      <nav aria-label="Main">
        <NavLink to="/" end>
          Play
        </NavLink>
        <NavLink to="/rounds">Repo rounds</NavLink>
        <NavLink to="/library">Skills</NavLink>
        {me && <NavLink to="/settings">Settings</NavLink>}
      </nav>
      <ThemeToggle />
      {meReady &&
        (me ? (
          <button
            type="button"
            className="topbar-btn plain"
            title={me.name ? `Signed in as ${me.name}` : undefined}
            onClick={onSignOut}
          >
            Sign out
          </button>
        ) : (
          <Link className="topbar-btn" to="/signin" state={{ from: "/rounds" }}>
            Sign in
          </Link>
        ))}
    </header>
  );
}
