import { useEffect, useRef } from "react";

export const PUBLIC_NOTICE =
  "Your task and both answers are made public after you vote. Don't paste secrets.";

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
        <h2 id="consent-title">Before your first battle</h2>
        <p>{PUBLIC_NOTICE}</p>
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
