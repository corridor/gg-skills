import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useOutletContext, useParams } from "react-router";
import type { ShellContext } from "../App";
import {
  ApiError,
  type Battle,
  type BattleEvent,
  CHATGPT_USAGE_URL,
  type Choice,
  createBattle,
  getBattle,
  giveConsent,
  openBattleStream,
  type Side,
  signIn,
  voteBattle,
} from "../api";
import { AnswerColumn } from "../components/AnswerColumn";
import { ChatGPTSignIn } from "../components/ChatGPTConnect";
import { ConsentDialog } from "../components/ConsentDialog";
import { FileCanvas } from "../components/FileCanvas";
import { FollowUpBox } from "../components/FollowUpBox";
import { SourceLink } from "../components/SourceLink";
import { VoteBar } from "../components/VoteBar";
import { errorMessage } from "./StartPage";

const FINAL = ["voted", "void", "auto"];
const VOTE_LABELS: Record<Choice, string> = {
  a: "A is better",
  b: "B is better",
  tie: "Tie",
  bad: "Both bad",
};

const sideEvents = (events: BattleEvent[], side: Side) => events.filter((e) => e.side === side);
const finished = (events: BattleEvent[]) => events.some((e) => e.kind === "done" || e.kind === "error");
// a follow-up turn is still working even though the earlier turns finished
const currentTurn = (b: Battle) => b.events.filter((e) => e.turn === b.turn);

export function BattlePage() {
  const { id = "" } = useParams();
  const { refreshBattles, refreshMe } = useOutletContext<ShellContext>();
  const navigate = useNavigate();
  const [battle, setBattle] = useState<Battle | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [lost, setLost] = useState(false);
  const [voting, setVoting] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [canvas, setCanvas] = useState<{ side: Side; path: string } | null>(null);
  const closeCanvas = useCallback(() => setCanvas(null), []);
  // A file panel belongs to one battle.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when the battle id changes
  useEffect(() => setCanvas(null), [id]);
  const statusRef = useRef<string | null>(null);
  const seq = useRef(0);

  // Snapshots replace everything; only the newest request may apply, so a slow
  // response can't overwrite a later vote or reveal.
  const apply = useCallback(async (load: () => Promise<Battle>) => {
    const mine = ++seq.current;
    try {
      const b = await load();
      if (mine !== seq.current) return;
      statusRef.current = b.status;
      setBattle(b);
      setLoadFailed(false);
    } catch (error) {
      if (mine === seq.current) throw error;
    }
  }, []);

  const refetch = useCallback(async () => {
    setLoadFailed(false);
    try {
      await apply(() => getBattle(id));
    } catch {
      setLoadFailed(true);
    }
  }, [apply, id]);

  useEffect(() => {
    statusRef.current = null;
    setBattle(null);
    setLoadFailed(false);
    void refetch();
  }, [refetch]);

  const isFinal = battle ? FINAL.includes(battle.status) : false;
  const loaded = battle !== null;

  useEffect(() => {
    if (!loaded || isFinal) return;
    const close = openBattleStream(
      id,
      (e) => {
        setLost(false);
        // The first connection replays every visible event: keep each id once.
        setBattle((b) =>
          b && !FINAL.includes(b.status) && !b.events.some((x) => x.id === e.id)
            ? { ...b, turn: Math.max(b.turn, e.turn), events: [...b.events, e] }
            : b,
        );
      },
      (s) => {
        setLost(false);
        if (s.status === statusRef.current) {
          setBattle((b) =>
            b && b.queue_position !== s.queue_position ? { ...b, queue_position: s.queue_position } : b,
          );
          return;
        }
        statusRef.current = s.status;
        setBattle(
          (b) =>
            b && {
              ...b,
              status: s.status,
              queue_position: s.queue_position,
              can_vote: s.status === "ready" && b.can_vote,
              can_follow_up: s.status === "ready" && b.can_follow_up,
            },
        );
        // `ready` opens voting; a final status brings the files and the reveal.
        if (s.status === "ready" || FINAL.includes(s.status)) void refetch();
      },
      () => setLost(true),
    );
    return close;
  }, [id, loaded, isFinal, refetch]);

  const vote = async (choice: Choice) => {
    setVoting(true);
    setError(null);
    try {
      await apply(() => voteBattle(id, choice));
      setLost(false);
      refreshBattles();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signIn();
      else if (e instanceof ApiError && e.status === 409) await refetch();
      else setError(errorMessage(e));
    } finally {
      setVoting(false);
    }
  };

  const runAgain = async () => {
    if (!battle) return;
    setRerunning(true);
    setError(null);
    try {
      const { id: next } = await createBattle({
        skill_id: battle.skill.id,
        harness: battle.harness,
        model: battle.model,
        task: battle.task,
        ...(battle.billing === "chatgpt" && { billing: battle.billing }),
      });
      refreshBattles();
      navigate(`/b/${next}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signIn();
      else if (e instanceof ApiError && e.status === 403 && e.code === "consent_required") setConsent(true);
      else setError(errorMessage(e));
    } finally {
      setRerunning(false);
    }
  };

  const agree = async () => {
    setRerunning(true);
    try {
      await giveConsent();
      refreshMe();
      setConsent(false);
    } catch (e) {
      setConsent(false);
      setRerunning(false);
      if (e instanceof ApiError && e.status === 401) signIn();
      else setError(errorMessage(e));
      return;
    }
    setRerunning(false);
    await runAgain();
  };

  const retryLoad = (
    <div className="verdict-block">
      <p className="error" role="alert">
        Couldn't load this battle.
      </p>
      <button type="button" className="btn-outlined" onClick={() => void refetch()}>
        Retry loading battle
      </button>
    </div>
  );

  if (!battle) {
    return loadFailed ? (
      retryLoad
    ) : (
      <p className="muted" role="status">
        Loading…
      </p>
    );
  }

  const { reveal } = battle;
  const planLimited = battle.failure_reason === "plan_limit";
  const dailyLimited = battle.failure_reason === "daily_limit";
  const chatgptDisconnected = battle.failure_reason === "chatgpt_disconnected";
  const running = battle.status === "running";
  const tagFor = (side: Side) =>
    reveal ? (reveal.skill_side === side ? `with ${battle.skill.name}` : "no skill") : null;
  const column = (side: Side) => (
    <AnswerColumn
      label={side === "a" ? "Answer A" : "Answer B"}
      events={sideEvents(battle.events, side)}
      files={battle.files[side]}
      openFile={canvas?.side === side ? canvas.path : null}
      onOpenFile={(path) => setCanvas({ side, path })}
      tag={tagFor(side)}
      failed={battle.status === "auto" && battle.failure_side === side}
      working={running && !finished(sideEvents(currentTurn(battle), side))}
    />
  );
  const other = reveal ? (reveal.skill_side === "a" ? "B" : "A") : "";

  return (
    <div className={canvas ? "battle with-canvas" : "battle"}>
      <div className="battle-head">
        <span className="battle-skill">{battle.skill.name}</span>
        <SourceLink href={battle.skill.source_url} name={battle.skill.name} />
        <span className="muted">
          {battle.harness_label} · {battle.model}
          {battle.billing === "chatgpt" && " · your ChatGPT plan"}
        </span>
      </div>
      <div className="battle-body">
        <div className="task-bubble">{battle.task}</div>
        {battle.status === "queued" && (
          <p
            className="muted"
            role="status"
          >{`Waiting for a free sandbox · ${battle.queue_position} ahead of you`}</p>
        )}
        <div className="answers">
          {column("a")}
          {column("b")}
        </div>
        {lost && !isFinal && (
          <p className="fine centered" role="status">
            Connection lost. Reconnecting…
          </p>
        )}
        {loadFailed && retryLoad}
        {battle.can_vote && <VoteBar onVote={vote} disabled={voting} />}
        {battle.status === "auto" && battle.failure_side && (
          <p className="verdict">{`Answer ${battle.failure_side.toUpperCase()} didn't finish (${battle.failure_reason ?? "unknown reason"}), so this battle was scored automatically.`}</p>
        )}
        {battle.status === "void" && !loadFailed && (
          <div className="verdict-block">
            {planLimited ? (
              <>
                <strong>Usage limit reached</strong>
                <p className="verdict">
                  Your ChatGPT plan's usage limit was reached. This battle doesn't count.
                </p>
                <a className="btn-primary" href={CHATGPT_USAGE_URL}>
                  Manage usage
                </a>
              </>
            ) : dailyLimited ? (
              <>
                <strong>Daily limit reached</strong>
                <p className="verdict">
                  You've used today's battles. This one doesn't count. Your limit resets at midnight UTC.
                </p>
              </>
            ) : chatgptDisconnected ? (
              <>
                <p className="verdict">Your ChatGPT connection ended. This battle doesn't count.</p>
                <ChatGPTSignIn />
              </>
            ) : (
              <>
                <p className="verdict">Something went wrong on our side. This battle doesn't count.</p>
                <button type="button" className="btn-primary" onClick={runAgain} disabled={rerunning}>
                  Run it again
                </button>
              </>
            )}
          </div>
        )}
        {reveal && (battle.status === "voted" || battle.status === "auto") && (
          <div className="verdict-block">
            <p className="verdict">
              {battle.vote && (
                <>
                  You voted <strong>{VOTE_LABELS[battle.vote]}</strong>.{" "}
                </>
              )}
              {`Answer ${reveal.skill_side.toUpperCase()} had ${battle.skill.name}, answer ${other} had no skill.`}
            </p>
            {reveal.outcome && <p className="muted">{reveal.outcome}</p>}
            <div className="verdict-actions">
              <Link to="/" className="btn-primary">
                New battle
              </Link>
              <Link to="/leaderboard" className="btn-outlined">
                Leaderboard
              </Link>
            </div>
          </div>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </div>
      {battle.can_follow_up && (
        <FollowUpBox battleId={id} onSent={() => void refetch()} onConflict={() => void refetch()} />
      )}
      {consent && <ConsentDialog busy={rerunning} onAgree={agree} onCancel={() => setConsent(false)} />}
      {canvas && (
        <FileCanvas
          battleId={battle.id}
          side={canvas.side}
          path={canvas.path}
          files={battle.files[canvas.side]}
          previewBase={battle.preview?.[canvas.side]}
          onSelect={(path) => setCanvas({ side: canvas.side, path })}
          onClose={closeCanvas}
        />
      )}
    </div>
  );
}
