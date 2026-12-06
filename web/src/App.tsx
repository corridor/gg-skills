import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Outlet, Route, Routes } from "react-router";
import { type ChatSummary, getMe, getMyChats, logout, type Me } from "./api";
import { ChatGPTWelcome } from "./components/ChatGPTConnect";
import { Sidebar } from "./components/Sidebar";
import { ChatPage } from "./pages/ChatPage";
import { LeaderboardPage } from "./pages/LeaderboardPage";
import { LibraryPage } from "./pages/LibraryPage";
import { SettingsPage } from "./pages/SettingsPage";
import { StartPage } from "./pages/StartPage";

export type ShellContext = {
  me: Me | null;
  signOut: () => void;
  onDisconnect: () => void;
  refreshMe: () => void;
  refreshChats: () => void;
};

function Shell() {
  const [me, setMe] = useState<Me | null>(null);
  const [chats, setChats] = useState<ChatSummary[]>([]);

  const refreshMe = useCallback(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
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
      <Sidebar me={me} chats={chats} onSignOut={signOut} onDisconnect={onDisconnect} />
      <main className="content">
        <Outlet context={{ me, signOut, onDisconnect, refreshMe, refreshChats } satisfies ShellContext} />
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
          <Route path="c/:id" element={<ChatPage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="leaderboard" element={<LeaderboardPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
