import { useEffect, useRef, useState } from "react";
import { acknowledgeChatGPTWelcome, CHATGPT_LOGIN_URL, CHATGPT_USAGE_URL } from "../api";
import logo from "../assets/chatgpt-logo-white.svg";

export function ChatGPTSignIn() {
  return (
    <a className="chatgpt-sign-in" href={CHATGPT_LOGIN_URL} data-oai-siwc-button="">
      <img src={logo} width={18} height={18} alt="" />
      Continue with ChatGPT
    </a>
  );
}

type Props = { connected: boolean; usingPlan: boolean; onToggle: () => void; disabled: boolean };

export function ChatGPTConnect({ connected, usingPlan, onToggle, disabled }: Props) {
  return (
    <div className="chatgpt-connect">
      {connected ? (
        <>
          <button
            type="button"
            className={usingPlan ? "pill pill-accent" : "pill"}
            aria-pressed={usingPlan}
            onClick={onToggle}
            disabled={disabled}
          >
            Using ChatGPT plan
          </button>
          <span className="fine">
            {usingPlan ? <a href={CHATGPT_USAGE_URL}>Manage usage</a> : "Using Corridor billing"}
          </span>
        </>
      ) : (
        <>
          <ChatGPTSignIn />
          <span className="fine">Run Codex battles on your own ChatGPT plan.</span>
        </>
      )}
    </div>
  );
}

export function ChatGPTWelcome({ onDismiss }: { onDismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  const dismiss = async () => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await acknowledgeChatGPTWelcome();
      onDismiss();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      className="dialog chatgpt-welcome"
      aria-labelledby="chatgpt-welcome-title"
      onCancel={(event) => {
        event.preventDefault();
        void dismiss();
      }}
    >
      <h2 id="chatgpt-welcome-title">You're using your ChatGPT plan</h2>
      <p>
        Eligible Codex battles use your ChatGPT plan. You can <a href={CHATGPT_USAGE_URL}>manage usage</a> in
        ChatGPT settings.
      </p>
      {failed && (
        <p className="error" role="alert">
          Couldn't save your choice. Please try again.
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn-primary" onClick={dismiss} disabled={busy}>
          Got it
        </button>
      </div>
    </dialog>
  );
}
