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
  voteChat,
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

const sideEvents = (events: ChatEvent[], side: Side) => events.filter((e) => e.side === side);
const finished = (events: ChatEvent[]) => events.some((e) => e.kind === "done" || e.kind === "error");
// a follow-up turn is still working even though the earlier turns finished
const currentTurn = (b: Chat) => b.events.filter((e) => e.turn === b.turn);

export function ChatPage() {
  const { id = "" } = useParams();
  const { refreshChats, refreshMe } = useOutletContext<ShellContext>();
  const navigate = useNavigate();
  const [chat, setChat] = useState<Chat | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [lost, setLost] = useState(false);
  const [voting, setVoting] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [canvas, setCanvas] = useState<{ side: Side; path: string } | null>(null);
  const closeCanvas = useCallback(() => setCanvas(null), []);
  // A file panel belongs to one chat.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when the chat id changes
  useEffect(() => setCanvas(null), [id]);
  const statusRef = useRef<string | null>(null);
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
        ...(chat.billing === "chatgpt" && { billing: chat.billing }),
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
  const running = chat.status === "running";
  const tagFor = (side: Side) =>
    reveal ? (reveal.skill_side === side ? `with ${chat.skill.name}` : "no skill") : null;
  const column = (side: Side) => (
    <AnswerColumn
      label={side === "a" ? "Answer A" : "Answer B"}
      events={sideEvents(chat.events, side)}
      files={chat.files[side]}
      openFile={canvas?.side === side ? canvas.path : null}
      onOpenFile={(path) => setCanvas({ side, path })}
      fileUrl={(path) => chatFileUrl(chat.id, side, path)}
      tag={tagFor(side)}
      failed={chat.status === "auto" && chat.failure_side === side}
      working={running && !finished(sideEvents(currentTurn(chat), side))}
    />
  );
  const other = reveal ? (reveal.skill_side === "a" ? "B" : "A") : "";

  return (
    <div className={canvas ? "chat with-canvas" : "chat"}>
      <div className="chat-head">
        <span className="chat-skill">{chat.skill.name}</span>
        <SourceLink href={chat.skill.source_url} name={chat.skill.name} />
        <span className="muted">
          {chat.harness_label} · {chat.model}
          {chat.billing === "chatgpt" && " · your ChatGPT plan"}
        </span>
      </div>
      <div className="chat-body">
        <div className="task-bubble">{chat.task}</div>
        {chat.status === "queued" && (
          <p
            className="muted"
            role="status"
          >{`Waiting for a free sandbox · ${chat.queue_position} ahead of you`}</p>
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
        {chat.can_vote && <VoteBar onVote={vote} disabled={voting} />}
        {chat.status === "auto" && chat.failure_side && (
          <p className="verdict">{`Answer ${chat.failure_side.toUpperCase()} didn't finish (${chat.failure_reason ?? "unknown reason"}), so this chat was scored automatically.`}</p>
        )}
        {chat.status === "void" && !loadFailed && (
          <div className="verdict-block">
            {planLimited ? (
              <>
                <strong>Usage limit reached</strong>
                <p className="verdict">
                  Your ChatGPT plan's usage limit was reached. This chat doesn't count.
                </p>
                <a className="btn-primary" href={CHATGPT_USAGE_URL}>
                  Manage usage
                </a>
              </>
            ) : dailyLimited ? (
              <>
                <strong>Daily limit reached</strong>
                <p className="verdict">
                  You've used today's chats. This one doesn't count. Your limit resets at midnight UTC.
                </p>
              </>
            ) : chatgptDisconnected ? (
              <>
                <p className="verdict">Your ChatGPT connection ended. This chat doesn't count.</p>
                <ChatGPTSignIn />
              </>
            ) : (
              <>
                <p className="verdict">Something went wrong on our side. This chat doesn't count.</p>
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
              <Link to="/" className="btn-primary">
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
      {chat.can_follow_up && (
        <FollowUpBox chatId={id} onSent={() => void refetch()} onConflict={() => void refetch()} />
      )}
      {consent && <ConsentDialog busy={rerunning} onAgree={agree} onCancel={() => setConsent(false)} />}
      {canvas && (
        <FileCanvas
          chatId={chat.id}
          side={canvas.side}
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
