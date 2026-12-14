import { useCallback, useEffect, useState } from "react";
import { useLocation, useNavigate, useOutletContext, useSearchParams } from "react-router";
import type { ShellContext } from "../App";
import { ApiError, createChat, getOptions, giveConsent, type Options, type Skill, signIn } from "../api";
import { type ChatRequest, Composer } from "../components/Composer";
import { ConsentDialog } from "../components/ConsentDialog";
import { forgetDraft } from "../draft";

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 422 && e.code === "moderation") return e.reason || "That task can't be used.";
    if (e.status === 429) return "You've reached today's chat limit.";
    if (e.status === 503 && e.code === "paused")
      return "Chats are paused for today. Please try again tomorrow.";
    if (e.status === 503) return "Task screening is unavailable right now. Please try again shortly.";
    if (e.status === 400 && e.code === "billing") return "Connect ChatGPT to use your plan for this chat.";
    if (e.status === 400) return "That task or choice isn't valid. Check it and try again.";
  }
  return "Something went wrong. Please try again.";
}

export function StartPage() {
  const { me, meReady, refreshMe, refreshChats } = useOutletContext<ShellContext>();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const chatgptUnavailable = params.get("chatgpt") === "unavailable";
  // A skill picked in the Library, or a task typed at the bottom of a finished chat, arrives with the navigation.
  const arrived = useLocation().state as { skill?: Skill; task?: string } | null;
  const fromLibrary = arrived?.skill;
  const [options, setOptions] = useState<Options | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<ChatRequest | null>(null);

  useEffect(() => {
    getOptions()
      .then(setOptions)
      .catch(() => setLoadFailed(true));
  }, []);

  const start = useCallback(
    async (v: ChatRequest) => {
      setBusy(true);
      setError(null);
      if (chatgptUnavailable) {
        setParams(
          (before) => {
            const next = new URLSearchParams(before);
            next.delete("chatgpt");
            return next;
          },
          { replace: true },
        );
      }
      try {
        const { id } = await createChat({
          skill_id: v.skillId,
          harness: v.harness,
          model: v.model,
          task: v.task,
          mode: v.mode,
          ...(v.billing && { billing: v.billing }),
        });
        // the chat has started: what was typed for it must not come back after a later sign-in
        forgetDraft();
        refreshChats();
        navigate(`/c/${id}`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          signIn();
          return;
        }
        if (e instanceof ApiError && e.status === 403 && e.code === "consent_required") {
          setPending(v);
        } else {
          if (e instanceof ApiError && e.code === "billing") refreshMe();
          setError(errorMessage(e));
        }
      } finally {
        setBusy(false);
      }
    },
    [chatgptUnavailable, navigate, refreshChats, refreshMe, setParams],
  );

  const submit = (v: ChatRequest) => {
    if (me && !me.consented) setPending(v);
    else void start(v);
  };

  const agree = async () => {
    const v = pending;
    if (!v) return;
    setBusy(true);
    try {
      await giveConsent();
      refreshMe();
      setPending(null);
    } catch (e) {
      setPending(null);
      if (e instanceof ApiError && e.status === 401) {
        signIn();
        return;
      }
      setError(errorMessage(e));
      setBusy(false);
      return;
    }
    setBusy(false);
    await start(v);
  };

  return (
    <div className="start">
      <div className="start-head">
        <h1>
          Find a skill. <em>See if it actually helps.</em>
        </h1>
      </div>
      {options ? (
        <Composer
          options={options}
          initialSkill={fromLibrary}
          initialTask={arrived?.task}
          key={fromLibrary?.id ?? arrived?.task ?? "new"}
          onSubmit={submit}
          busy={busy}
          chatgptConnected={me?.chatgpt_connected}
          signedOut={meReady && !me}
          signedIn={!!me}
        />
      ) : (
        <p className="muted" role={loadFailed ? "alert" : "status"}>
          {loadFailed ? "Couldn't load the page. Please refresh it." : "Loading…"}
        </p>
      )}
      {(error || chatgptUnavailable) && (
        <p className="error" role="alert">
          {error || "Couldn’t connect to ChatGPT. Try signing in again."}
        </p>
      )}
      {pending && <ConsentDialog busy={busy} onAgree={agree} onCancel={() => setPending(null)} />}
    </div>
  );
}
