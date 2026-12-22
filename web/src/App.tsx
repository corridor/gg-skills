import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Link, Navigate, Outlet, Route, Routes, useLocation } from "react-router";
import { getMe, logout, type Me } from "./api";
import { Sidebar } from "./components/Sidebar";
import { GameLeaderboardPage } from "./pages/GameLeaderboardPage";
import { GamePage } from "./pages/GamePage";
import { LibraryPage } from "./pages/LibraryPage";
import { RoundPage } from "./pages/RoundPage";
import { RoundsPage } from "./pages/RoundsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SignInPage } from "./pages/SignInPage";

export type ShellContext = {
  me: Me | null;
  /** True once the first sign-in check has answered, so a signed-in visitor never sees the signed-out state. */
  meReady?: boolean;
  signOut: () => void;
  refreshMe: () => void;
};

function Shell() {
  const [me, setMe] = useState<Me | null>(null);
  const [meReady, setMeReady] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const { pathname } = useLocation();
  // biome-ignore lint/correctness/useExhaustiveDependencies: close the drawer whenever the page changes
  useEffect(() => setNavOpen(false), [pathname]);

  const refreshMe = useCallback(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null))
      .finally(() => setMeReady(true));
  }, []);
  useEffect(refreshMe, [refreshMe]);

  const signOut = () => {
    logout().finally(() => setMe(null));
  };

  return (
    <div className="shell">
      <header className="mobile-bar">
        <button
          type="button"
          className="icon-btn"
          aria-label="Open menu"
          aria-expanded={navOpen}
          onClick={() => setNavOpen(true)}
        >
          <svg
            width="22"
            height="22"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <path d="M4 7h16M4 12h10M4 17h16" />
          </svg>
        </button>
        <Link to="/" className="brand">
          GG Skills
        </Link>
      </header>
      <div
        className={navOpen ? "drawer-backdrop open" : "drawer-backdrop"}
        onClick={() => setNavOpen(false)}
        aria-hidden="true"
      />
      <Sidebar me={me} onSignOut={signOut} open={navOpen} />
      <main className="content">
        <Outlet context={{ me, meReady, signOut, refreshMe } satisfies ShellContext} />
      </main>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<GamePage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="leaderboard" element={<GameLeaderboardPage />} />
          <Route path="rounds" element={<RoundsPage />} />
          <Route path="rounds/:slug" element={<RoundPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="signin" element={<SignInPage />} />
          {/* links to the pages that are gone */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
