import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useOutletContext, useParams } from "react-router";
import type { ShellContext } from "../App";
import {
  ApiError,
  CHATGPT_USAGE_URL,
  type Chat,
  type ChatEvent,
  type Choice,
  chatFileUrl,
  createChat,
  getChat,
  giveConsent,
  openChatStream,
  type Side,
  signIn,
  stopChat,
  voteChat,
} from "../api";
import { AnswerColumn } from "../components/AnswerColumn";
import { ChatGPTSignIn } from "../components/ChatGPTConnect";
import { ConsentDialog } from "../components/ConsentDialog";
import { FileCanvas } from "../components/FileCanvas";
import { type BarMode, FollowUpBox } from "../components/FollowUpBox";
import { LocalSetup, useBridge } from "../components/LocalSetup";
import { SourceLink } from "../components/SourceLink";
import { VoteBar } from "../components/VoteBar";
import { isLocalTurnActive, LOCAL_CLI, startLocalTurn, stopLocalTurn } from "../local";
import { errorMessage } from "./StartPage";

const FINAL = ["voted", "void", "auto"];
const VOTE_LABELS: Record<Choice, string> = {
  a: "A is better",
  b: "B is better",
  tie: "Tie",
  bad: "Both bad",
};

const sideEvents = (events: ChatEvent[], side: Side) => events.filter((e) => e.side === side);
const finished = (events: ChatEvent[]) => events.some((e) => e.kind === "done" || e.kind === "error");
const turnEvents = (events: ChatEvent[], turn: number) => events.filter((e) => e.turn === turn);
const sameFiles = (x: Chat["files"], y: Chat["files"]) =>
  x.a.join("\n") === y.a.join("\n") && x.b.join("\n") === y.b.join("\n");

/** What the visitor sent for each turn: the task first, then each follow-up. */
function turnsOf(chat: Chat): { turn: number; text: string }[] {
  const last = Math.max(1, chat.turn, ...chat.events.map((e) => e.turn));
  const sent = new Map((chat.messages ?? []).map((m) => [m.turn, m.text]));
  return Array.from({ length: last }, (_, i) => ({
    turn: i + 1,
    text: i === 0 ? chat.task : (sent.get(i + 1) ?? ""),
  }));
}

/** How close to the bottom (px) still counts as "at the bottom", so a little scroll wobble doesn't stop following. */
const FOLLOW_SLACK = 120;

/**
 * While answers are being written, keeps the page scrolled to its bottom as the text grows, the way a chat app does.
 * Scrolling up stops following; scrolling back to the bottom starts it again.
 */
function useFollowBottom(body: React.RefObject<HTMLElement | null>, active: boolean) {
  const following = useRef(true);
  useEffect(() => {
    if (!active) return;
    const el = body.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const root = document.scrollingElement ?? document.documentElement;
    const atBottom = () => root.scrollHeight - (root.scrollTop + window.innerHeight) <= FOLLOW_SLACK;
    following.current = true;
    const onScroll = () => {
      following.current = atBottom();
    };
    // a wheel or touch upwards is the reader taking over, even before the page has moved far
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY < 0) following.current = false;
    };
    const follow = () => {
      if (following.current) window.scrollTo({ top: root.scrollHeight, behavior: "instant" });
    };
    const grows = new ResizeObserver(follow);
    grows.observe(el);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("wheel", onWheel, { passive: true });
    follow();
    return () => {
      grows.disconnect();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("wheel", onWheel);
    };
  }, [body, active]);
}

export function ChatPage() {
  const { id = "" } = useParams();
  const { refreshChats, refreshMe } = useOutletContext<ShellContext>();
  const navigate = useNavigate();
  const [chat, setChat] = useState<Chat | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [lost, setLost] = useState(false);
  const [voting, setVoting] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [canvas, setCanvas] = useState<{ side: Side; path: string } | null>(null);
  const closeCanvas = useCallback(() => setCanvas(null), []);
  // A file panel belongs to one chat.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when the chat id changes
  useEffect(() => setCanvas(null), [id]);
  const statusRef = useRef<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  useFollowBottom(bodyRef, chat?.status === "running");
  const seq = useRef(0);

  // Snapshots replace everything; only the newest request may apply, so a slow
  // response can't overwrite a later vote or reveal.
  const apply = useCallback(async (load: () => Promise<Chat>) => {
    const mine = ++seq.current;
    try {
      const b = await load();
      if (mine !== seq.current) return;
      statusRef.current = b.status;
      setChat(b);
      setLoadFailed(false);
    } catch (error) {
      if (mine === seq.current) throw error;
    }
  }, []);

  const refetch = useCallback(async () => {
    setLoadFailed(false);
    try {
      await apply(() => getChat(id));
    } catch {
      setLoadFailed(true);
    }
  }, [apply, id]);

  useEffect(() => {
    statusRef.current = null;
    setChat(null);
    setLoadFailed(false);
    void refetch();
  }, [refetch]);

  const isFinal = chat ? FINAL.includes(chat.status) : false;
  const loaded = chat !== null;

  // A chat on the visitor's own computer: this page runs its turn on gg-login, once gg-login answers.
  const localTurn =
    chat?.billing === "local" && chat.is_owner && chat.status === "running" ? chat.turn : null;
  const localCli = chat ? LOCAL_CLI[chat.harness] : undefined;
  const [localStarted, setLocalStarted] = useState<string | null>(null);
  const waitingForBridge =
    localTurn !== null && localStarted !== `${id}:${localTurn}` && !isLocalTurnActive(id);
  const bridge = useBridge(waitingForBridge);
  useEffect(() => {
    if (localTurn === null || !bridge?.allowed || !localCli || !bridge.clis?.[localCli]?.found) return;
    setLocalStarted(`${id}:${localTurn}`);
    startLocalTurn(id, localTurn).catch((e) => {
      // 409: the turn was already cut off or is over; the chat says how it ended
      if (e instanceof ApiError && e.status === 409) void refetch();
      else if (e instanceof ApiError && e.status === 401) signIn();
      else setError(errorMessage(e));
    });
  }, [id, localTurn, localCli, bridge, refetch]);
  // a local chat that ended (stopped, voided) stops its CLIs on gg-login
  useEffect(() => {
    if (isFinal) stopLocalTurn(id);
  }, [id, isFinal]);

  useEffect(() => {
    if (!loaded || isFinal) return;
    const close = openChatStream(
      id,
      (e) => {
        setLost(false);
        // The first connection replays every visible event: keep each id once.
        setChat((b) =>
          b && !FINAL.includes(b.status) && !b.events.some((x) => x.id === e.id)
            ? { ...b, turn: Math.max(b.turn, e.turn), events: [...b.events, e] }
            : b,
        );
      },
      (s) => {
        setLost(false);
        if (s.status === statusRef.current) {
          setChat((b) =>
            b && b.queue_position !== s.queue_position ? { ...b, queue_position: s.queue_position } : b,
          );
          return;
        }
        statusRef.current = s.status;
        setChat(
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
      // a side's files arrive as soon as that side ends, not when both have
      (files) => setChat((b) => (b && !sameFiles(b.files, files) ? { ...b, files } : b)),
    );
    return close;
  }, [id, loaded, isFinal, refetch]);

  const vote = async (choice: Choice) => {
    setVoting(true);
    setError(null);
    try {
      await apply(() => voteChat(id, choice));
      setLost(false);
      refreshChats();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signIn();
      else if (e instanceof ApiError && e.status === 409) await refetch();
      else setError(errorMessage(e));
    } finally {
      setVoting(false);
    }
  };

  const stop = async () => {
    setStopping(true);
    setError(null);
    stopLocalTurn(id);
    try {
      await apply(() => stopChat(id));
      refreshChats();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signIn();
      else if (e instanceof ApiError && e.status === 409) await refetch();
      else setError(errorMessage(e));
    } finally {
      setStopping(false);
    }
  };

  const runAgain = async () => {
    if (!chat) return;
    setRerunning(true);
    setError(null);
    try {
      const { id: next } = await createChat({
        skill_id: chat.skill.id,
        harness: chat.harness,
        model: chat.model,
        task: chat.task,
        mode: chat.mode,
        ...((chat.billing === "chatgpt" || chat.billing === "local") && { billing: chat.billing }),
      });
      refreshChats();
      navigate(`/c/${next}`);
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
        Couldn't load this chat.
      </p>
      <button type="button" className="btn-outlined" onClick={() => void refetch()}>
        Retry loading chat
      </button>
    </div>
  );

  if (!chat) {
    return loadFailed ? (
      retryLoad
    ) : (
      <p className="muted" role="status">
        Loading…
      </p>
    );
  }

  const { reveal } = chat;
  const planLimited = chat.failure_reason === "plan_limit";
  const dailyLimited = chat.failure_reason === "daily_limit";
  const chatgptDisconnected = chat.failure_reason === "chatgpt_disconnected";
  const stopped = chat.failure_reason === "stopped";
  const interrupted = chat.failure_reason === "interrupted";
  const localFailed = chat.failure_reason === "local_failed";
  // what the CLI on the visitor's computer said when it failed (a usage limit, an expired sign-in): gg-login's
  // report comes after the parser's generic "did not complete" line
  const localErrors = chat.events
    .filter((e) => e.kind === "error" && typeof e.payload.message === "string")
    .map((e) => String(e.payload.message))
    .slice(-1);
  const running = chat.status === "running";
  // A chat that just uses the skill has one answer, side a, with the skill; there is nothing to vote on or reveal.
  const single = chat.mode === "use";
  // Why the answer stopped, when the agent itself failed rather than something on our side.
  const agentFailed = ["timeout", "token_cap", "crashed"].includes(chat.failure_reason ?? "");
  const tagFor = (side: Side) =>
    single
      ? `with ${chat.skill.name}`
      : reveal
        ? reveal.skill_side === side
          ? `with ${chat.skill.name}`
          : "no skill"
        : null;
  const turns = turnsOf(chat);
  const lastTurn = turns[turns.length - 1].turn;
  // With a file open, the chat beside it shows only the answer that file belongs to.
  const shownSides: Side[] = single ? ["a"] : canvas ? [canvas.side] : ["a", "b"];
  const column = (side: Side, turn: number) => {
    const events = turnEvents(sideEvents(chat.events, side), turn);
    const latest = turn === lastTurn;
    return (
      <AnswerColumn
        key={`${turn}-${side}`}
        label={single ? "Answer" : side === "a" ? "Answer A" : "Answer B"}
        events={events}
        files={chat.files[side]}
        listFiles={latest}
        openFile={canvas?.side === side ? canvas.path : null}
        onOpenFile={(path) => setCanvas({ side, path })}
        fileUrl={(path) => chatFileUrl(chat.id, side, path)}
        tag={tagFor(side)}
        failed={latest && chat.status === "auto" && chat.failure_side === side}
        working={latest && running && !finished(events)}
      />
    );
  };
  // A follow-up shows at once, above answers that are about to be written, before the server confirms it.
  const sent = (text: string, turn: number) => {
    statusRef.current = "running";
    setChat(
      (b) =>
        b && {
          ...b,
          status: "running",
          turn: Math.max(b.turn, turn),
          messages: [...(b.messages ?? []).filter((m) => m.turn !== turn), { turn, text }],
          can_vote: false,
          can_follow_up: false,
        },
    );
    void refetch();
  };
  // The bar at the bottom is always there: a follow-up while the chat takes one, a stop button while its owner
  // waits on the answers, otherwise the start of a new chat.
  const barMode: BarMode = chat.can_follow_up
    ? "follow-up"
    : chat.is_owner && (chat.status === "queued" || running)
      ? "running"
      : "new-chat";
  const other = reveal ? (reveal.skill_side === "a" ? "B" : "A") : "";

  return (
    <div className={canvas ? "chat with-canvas" : "chat"}>
      <div className="chat-head">
        <span className="chat-skill">{chat.skill.name}</span>
        <SourceLink href={chat.skill.source_url} name={chat.skill.name} />
        <span className="muted">
          {chat.harness_label} · {chat.model}
          {chat.billing === "chatgpt" && " · your ChatGPT plan"}
          {chat.billing === "local" && " · on your computer"}
        </span>
        <span className="chat-mode">{single ? "Just use" : "Blind test"}</span>
      </div>
      <div className="chat-body" ref={bodyRef}>
        {turns.map(({ turn, text }) => (
          <section
            key={turn}
            className="chat-turn"
            aria-label={turn === 1 ? "Task" : `Follow-up ${turn - 1}`}
          >
            {text && <div className="task-bubble">{text}</div>}
            <div className={shownSides.length === 1 ? "answers one" : "answers"}>
              {shownSides.map((side) => column(side, turn))}
            </div>
          </section>
        ))}
        {chat.status === "queued" && (
          <p
            className="muted"
            role="status"
          >{`Waiting for a free sandbox · ${chat.queue_position} ahead of you`}</p>
        )}
        {waitingForBridge && <LocalSetup health={bridge} cli={localCli} cliLabel={chat.harness_label} />}
        {lost && !isFinal && (
          <p className="fine centered" role="status">
            Connection lost. Reconnecting…
          </p>
        )}
        {loadFailed && retryLoad}
        {chat.can_vote && <VoteBar onVote={vote} disabled={voting} />}
        {chat.status === "auto" && chat.failure_side && (
          <p className="verdict">{`Answer ${chat.failure_side.toUpperCase()} didn't finish (${chat.failure_reason ?? "unknown reason"}), so this chat was scored automatically.`}</p>
        )}
        {chat.status === "void" && !loadFailed && (
          <div className="verdict-block">
            {stopped ? (
              <p className="verdict">
                {single ? "You stopped this chat." : "You stopped this chat. It doesn't count."}
              </p>
            ) : interrupted || localFailed ? (
              <>
                <p className="verdict">
                  {interrupted
                    ? "The run on your computer stopped before it finished: the page was closed or reloaded, or gg-login stopped."
                    : "The CLI on your computer didn't finish."}
                  {!single && " This chat doesn't count."}
                </p>
                {localErrors.map((message) => (
                  <p key={message} className="muted">
                    {message}
                  </p>
                ))}
                <button type="button" className="btn-primary" onClick={runAgain} disabled={rerunning}>
                  Run it again
                </button>
              </>
            ) : planLimited ? (
              <>
                <strong>Usage limit reached</strong>
                <p className="verdict">
                  {single
                    ? "Your ChatGPT plan's usage limit was reached."
                    : "Your ChatGPT plan's usage limit was reached. This chat doesn't count."}
                </p>
                <a className="btn-primary" href={CHATGPT_USAGE_URL}>
                  Manage usage
                </a>
              </>
            ) : dailyLimited ? (
              <>
                <strong>Daily limit reached</strong>
                <p className="verdict">
                  {single
                    ? "You've used today's chats. Your limit resets at midnight UTC."
                    : "You've used today's chats. This one doesn't count. Your limit resets at midnight UTC."}
                </p>
              </>
            ) : chatgptDisconnected ? (
              <>
                <p className="verdict">
                  {single
                    ? "Your ChatGPT connection ended."
                    : "Your ChatGPT connection ended. This chat doesn't count."}
                </p>
                <ChatGPTSignIn />
              </>
            ) : (
              <>
                <p className="verdict">
                  {!single
                    ? "Something went wrong on our side. This chat doesn't count."
                    : agentFailed
                      ? `The answer didn't finish (${chat.failure_reason}).`
                      : "Something went wrong on our side."}
                </p>
                <button type="button" className="btn-primary" onClick={runAgain} disabled={rerunning}>
                  Run it again
                </button>
              </>
            )}
          </div>
        )}
        {reveal && (chat.status === "voted" || chat.status === "auto") && (
          <div className="verdict-block">
            <p className="verdict">
              {chat.vote && (
                <>
                  You voted <strong>{VOTE_LABELS[chat.vote]}</strong>.{" "}
                </>
              )}
              {`Answer ${reveal.skill_side.toUpperCase()} had ${chat.skill.name}, answer ${other} had no skill.`}
            </p>
            {reveal.outcome && <p className="muted">{reveal.outcome}</p>}
            <div className="verdict-actions">
              <Link to="/test" className="btn-primary">
                New chat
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
      <FollowUpBox
        key={barMode}
        chatId={id}
        mode={barMode}
        onSent={sent}
        onConflict={() => void refetch()}
        onStop={() => void stop()}
        stopping={stopping}
        onNewChat={(task) => navigate("/test", { state: { task } })}
        single={single}
      />
      {consent && <ConsentDialog busy={rerunning} onAgree={agree} onCancel={() => setConsent(false)} />}
      {canvas && (
        <FileCanvas
          chatId={chat.id}
          side={canvas.side}
          label={single ? "Answer" : undefined}
          path={canvas.path}
          files={chat.files[canvas.side]}
          previewBase={chat.preview?.[canvas.side]}
          onSelect={(path) => setCanvas({ side: canvas.side, path })}
          onClose={closeCanvas}
        />
      )}
    </div>
  );
}
