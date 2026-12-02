import { type FormEvent, useId, useState } from "react";
import { ApiError, sendFollowUp, signIn } from "../api";
import { errorMessage } from "../pages/StartPage";

type Props = {
  battleId: string;
  /** Called after the follow-up is accepted; the page refetches the battle, which is now running. */
  onSent: () => void;
  /** Called when the battle changed under us (e.g. it was voted on); the page refetches it. */
  onConflict: () => void;
};

function followUpError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 409 && e.code === "follow_up_closed") return "Follow-ups are closed for this battle.";
    if (e.status === 429) return "You've reached today's limit.";
  }
  return errorMessage(e);
}

export function FollowUpBox({ battleId, onSent, onConflict }: Props) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();
  const canSend = text.trim().length > 0 && !busy;

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!canSend) return;
    setBusy(true);
    setError(null);
    try {
      await sendFollowUp(battleId, text.trim());
      setText("");
      onSent();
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
          Follow-up for both answers
        </label>
        <textarea
          id="followup"
          rows={1}
          placeholder="Ask both a follow-up…"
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
        <button type="submit" className="followup-send" aria-label="Send to both" disabled={!canSend}>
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
      </div>
      {error && (
        <p id={errorId} className="fine centered error" role="alert">
          {error}
        </p>
      )}
      <p className="fine centered">Both answers get the same follow-up. Voting ends the battle.</p>
    </form>
  );
}
