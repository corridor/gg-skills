import { type FormEvent, useId, useState } from "react";
import { ApiError, sendFollowUp, signIn } from "../api";
import { errorMessage } from "../pages/StartPage";

/**
 * What the bar at the bottom of a chat does right now: send a follow-up to the answers, stop them being written,
 * or (once the chat can take no more follow-ups) start a new chat with what was typed.
 */
export type BarMode = "follow-up" | "running" | "new-chat";

type Props = {
  chatId: string;
  mode: BarMode;
  /** Called with what was sent and its turn once the follow-up is accepted; the chat is now running. */
  onSent: (text: string, turn: number) => void;
  /** Called when the chat changed under us (e.g. it was voted on); the page refetches it. */
  onConflict: () => void;
  /** Stops the chat while its answers are being written. */
  onStop?: () => void;
  stopping?: boolean;
  /** Starts a new chat with this task. */
  onNewChat?: (task: string) => void;
  /** The chat just uses the skill: one answer, no vote. */
  single?: boolean;
};

function followUpError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 409 && e.code === "follow_up_closed") return "Follow-ups are closed for this chat.";
    if (e.status === 429) return "You've reached today's limit.";
  }
  return errorMessage(e);
}

const PLACEHOLDER: Record<BarMode, string> = {
  "follow-up": "Ask both a follow-up…",
  running: "Ask both a follow-up…",
  "new-chat": "Start a new chat…",
};

const NOTE: Record<BarMode, string> = {
  "follow-up": "Both answers get the same follow-up. Voting ends the chat.",
  running: "Both answers are being written. Stopping ends this chat and it won't count.",
  "new-chat": "This chat is over. What you type here starts a new one.",
};

// The same, for a chat with one answer and no vote.
const SINGLE_PLACEHOLDER: Record<BarMode, string> = {
  ...PLACEHOLDER,
  "follow-up": "Ask a follow-up…",
  running: "Ask a follow-up…",
};

const SINGLE_NOTE: Record<BarMode, string> = {
  ...NOTE,
  "follow-up": "You can keep asking: the agent picks up where it left off.",
  running: "The answer is being written. Stopping ends this chat.",
};

export function FollowUpBox({
  chatId,
  mode,
  onSent,
  onConflict,
  onStop,
  stopping = false,
  onNewChat,
  single = false,
}: Props) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();
  const running = mode === "running";
  const canSend = text.trim().length > 0 && !busy && !running;

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!canSend) return;
    if (mode === "new-chat") {
      onNewChat?.(text.trim());
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const sent = text.trim();
      const { turn } = await sendFollowUp(chatId, sent);
      setText("");
      onSent(sent, turn);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) signIn();
      else if (err instanceof ApiError && err.status === 409 && err.code !== "follow_up_closed") onConflict();
      else setError(followUpError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="followup" onSubmit={submit}>
      <div className="followup-box">
        <label htmlFor="followup" className="sr-only">
          {mode === "new-chat" ? "Task for a new chat" : single ? "Follow-up" : "Follow-up for both answers"}
        </label>
        <textarea
          id="followup"
          rows={1}
          placeholder={(single ? SINGLE_PLACEHOLDER : PLACEHOLDER)[mode]}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void submit();
            }
          }}
          aria-describedby={error ? errorId : undefined}
          maxLength={4000}
        />
        {running ? (
          <button
            type="button"
            className="followup-send stop"
            aria-label="Stop"
            title="Stop"
            onClick={onStop}
            disabled={stopping}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="4" y="4" width="16" height="16" rx="3" fill="currentColor" />
            </svg>
          </button>
        ) : (
          <button
            type="submit"
            className="followup-send"
            aria-label={mode === "new-chat" ? "Start a new chat" : single ? "Send" : "Send to both"}
            disabled={!canSend}
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 19V5" />
              <path d="m5 12 7-7 7 7" />
            </svg>
          </button>
        )}
      </div>
      {error && (
        <p id={errorId} className="fine centered error" role="alert">
          {error}
        </p>
      )}
      <p className="fine centered">{(single ? SINGLE_NOTE : NOTE)[mode]}</p>
    </form>
  );
}
