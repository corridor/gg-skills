import { useCallback, useEffect, useState } from "react";
import { useNavigate, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import {
  ApiError,
  createBattle,
  getOptions,
  getSkills,
  giveConsent,
  type Options,
  type Skill,
  signIn,
} from "../api";
import { type BattleRequest, Composer } from "../components/Composer";
import { ConsentDialog, PUBLIC_NOTICE } from "../components/ConsentDialog";

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 422 && e.code === "moderation") return e.reason || "That task can't be used.";
    if (e.status === 429) return "You've reached today's battle limit.";
    if (e.status === 503 && e.code === "paused")
      return "Battles are paused for today. Please try again tomorrow.";
    if (e.status === 503) return "Task screening is unavailable right now. Please try again shortly.";
    if (e.status === 400) return "That task or choice isn't valid. Check it and try again.";
  }
  return "Something went wrong. Please try again.";
}

export function StartPage() {
  const { me, refreshMe, refreshBattles } = useOutletContext<ShellContext>();
  const navigate = useNavigate();
  const [skills, setSkills] = useState<Skill[]>([]);
  const [options, setOptions] = useState<Options | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<BattleRequest | null>(null);

  useEffect(() => {
    Promise.all([getSkills("", 100), getOptions()])
      .then(([s, o]) => {
        setSkills(s);
        setOptions(o);
      })
      .catch(() => setLoadFailed(true));
  }, []);

  const search = useCallback((q: string, signal: AbortSignal) => getSkills(q, 20, signal), []);

  const start = useCallback(
    async (v: BattleRequest) => {
      setBusy(true);
      setError(null);
      try {
        const { id } = await createBattle({
          skill_id: v.skillId,
          harness: v.harness,
          model: v.model,
          task: v.task,
        });
        refreshBattles();
        navigate(`/b/${id}`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          signIn();
          return;
        }
        if (e instanceof ApiError && e.status === 403 && e.code === "consent_required") {
          setPending(v);
        } else {
          setError(errorMessage(e));
        }
      } finally {
        setBusy(false);
      }
    },
    [navigate, refreshBattles],
  );

  const submit = (v: BattleRequest) => {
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
        <h1>Does this skill actually help?</h1>
        <p>You get two answers, one with the skill and one without. Pick the better one.</p>
      </div>
      {options ? (
        <Composer skills={skills} options={options} onSubmit={submit} busy={busy} onSearch={search} />
      ) : (
        <p className="muted" role={loadFailed ? "alert" : "status"}>
          {loadFailed ? "Couldn't load skills. Please refresh the page." : "Loading…"}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <p className="fine centered">{PUBLIC_NOTICE}</p>
      {pending && <ConsentDialog busy={busy} onAgree={agree} onCancel={() => setPending(null)} />}
    </div>
  );
}
