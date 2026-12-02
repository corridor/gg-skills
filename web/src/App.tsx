import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Outlet, Route, Routes } from "react-router";
import { type BattleSummary, getMe, getMyBattles, logout, type Me } from "./api";
import { Sidebar } from "./components/Sidebar";
import { StartPage } from "./pages/StartPage";

export type ShellContext = {
  me: Me | null;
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

  return (
    <div className="shell">
      <Sidebar me={me} battles={battles} onSignOut={signOut} />
      <main className="content">
        <Outlet context={{ me, refreshMe, refreshBattles } satisfies ShellContext} />
      </main>
    </div>
  );
}

// Tasks 13 and 14 replace these placeholders with the Battle and Leaderboard pages.
const Soon = ({ name }: { name: string }) => <p className="muted">{name} is coming soon.</p>;

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<StartPage />} />
          <Route path="b/:id" element={<Soon name="Battle" />} />
          <Route path="leaderboard" element={<Soon name="Leaderboard" />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
