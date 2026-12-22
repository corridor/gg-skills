import { useEffect, useRef } from "react";

type Props = { busy: boolean; onAgree: () => void; onCancel: () => void };

export function ConsentDialog({ busy, onAgree, onCancel }: Props) {
  const agree = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    agree.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <div className="scrim">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="consent-title">
        <h2 id="consent-title">Before your first message</h2>
        <p>
          GG Skills keeps your messages, the AI's replies and the files it changes. Don't paste secrets into
          them.
        </p>
        <div className="dialog-actions">
          <button type="button" className="btn-outlined" onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="btn-primary" ref={agree} onClick={onAgree} disabled={busy}>
            I agree
          </button>
        </div>
      </div>
    </div>
  );
}
