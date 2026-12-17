import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Link, Outlet, Route, Routes, useLocation } from "react-router";
import { type ChatSummary, getMe, getMyChats, logout, type Me } from "./api";
import { ChatGPTWelcome } from "./components/ChatGPTConnect";
import { Sidebar } from "./components/Sidebar";
import { ChatPage } from "./pages/ChatPage";
import { GameLeaderboardPage } from "./pages/GameLeaderboardPage";
import { HomePage } from "./pages/GamePage";
import { LeaderboardPage } from "./pages/LeaderboardPage";
import { LibraryPage } from "./pages/LibraryPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SignInPage } from "./pages/SignInPage";
import { StartPage } from "./pages/StartPage";

export type ShellContext = {
  me: Me | null;
  /** True once the first sign-in check has answered, so a signed-in visitor never sees the signed-out state. */
  meReady?: boolean;
  signOut: () => void;
  onDisconnect: () => void;
  refreshMe: () => void;
  refreshChats: () => void;
};

function Shell() {
  const [me, setMe] = useState<Me | null>(null);
  const [meReady, setMeReady] = useState(false);
  const [chats, setChats] = useState<ChatSummary[]>([]);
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
  const refreshChats = useCallback(() => {
    getMyChats()
      .then(setChats)
      .catch(() => setChats([]));
  }, []);

  useEffect(() => {
    refreshMe();
    refreshChats();
  }, [refreshMe, refreshChats]);

  const signOut = () => {
    logout().finally(() => {
      setMe(null);
      setChats([]);
    });
  };

  const onDisconnect = () =>
    setMe((user) => user && { ...user, chatgpt_connected: false, chatgpt_welcome_pending: false });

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
        <Link to="/test" className="icon-btn" aria-label="Test a skill">
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M12 20h9" />
            <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
          </svg>
        </Link>
      </header>
      <div
        className={navOpen ? "drawer-backdrop open" : "drawer-backdrop"}
        onClick={() => setNavOpen(false)}
        aria-hidden="true"
      />
      <Sidebar me={me} chats={chats} onSignOut={signOut} onDisconnect={onDisconnect} open={navOpen} />
      <main className="content">
        <Outlet
          context={{ me, meReady, signOut, onDisconnect, refreshMe, refreshChats } satisfies ShellContext}
        />
      </main>
      {me?.chatgpt_welcome_pending && (
        <ChatGPTWelcome
          onDismiss={() => setMe((user) => user && { ...user, chatgpt_welcome_pending: false })}
        />
      )}
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<HomePage />} />
          <Route path="test" element={<StartPage />} />
          <Route path="c/:id" element={<ChatPage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="leaderboard" element={<GameLeaderboardPage />} />
          <Route path="ratings" element={<LeaderboardPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="signin" element={<SignInPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
