import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Outlet, Route, Routes } from "react-router";
import { type BattleSummary, getMe, getMyBattles, logout, type Me } from "./api";
import { ChatGPTWelcome } from "./components/ChatGPTConnect";
import { Sidebar } from "./components/Sidebar";
import { BattlePage } from "./pages/BattlePage";
import { LeaderboardPage } from "./pages/LeaderboardPage";
import { SettingsPage } from "./pages/SettingsPage";
import { StartPage } from "./pages/StartPage";

export type ShellContext = {
  me: Me | null;
  signOut: () => void;
  onDisconnect: () => void;
  refreshMe: () => void;
  refreshBattles: () => void;
};

function Shell() {
  const [me, setMe] = useState<Me | null>(null);
  const [battles, setBattles] = useState<BattleSummary[]>([]);

  const refreshMe = useCallback(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);
  const refreshBattles = useCallback(() => {
    getMyBattles()
      .then(setBattles)
      .catch(() => setBattles([]));
  }, []);

  useEffect(() => {
    refreshMe();
    refreshBattles();
  }, [refreshMe, refreshBattles]);

  const signOut = () => {
    logout().finally(() => {
      setMe(null);
      setBattles([]);
    });
  };

  const onDisconnect = () =>
    setMe((user) => user && { ...user, chatgpt_connected: false, chatgpt_welcome_pending: false });

  return (
    <div className="shell">
      <Sidebar me={me} battles={battles} onSignOut={signOut} onDisconnect={onDisconnect} />
      <main className="content">
        <Outlet context={{ me, signOut, onDisconnect, refreshMe, refreshBattles } satisfies ShellContext} />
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
          <Route index element={<StartPage />} />
          <Route path="b/:id" element={<BattlePage />} />
          <Route path="leaderboard" element={<LeaderboardPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
