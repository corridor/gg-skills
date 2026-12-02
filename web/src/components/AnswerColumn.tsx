import { useId, useState } from "react";
import { type BattleEvent, battleFileUrl, type Side } from "../api";
import { FilePreview, FileRow } from "./FilePreview";

type Props = {
  label: "Answer A" | "Answer B";
  events: BattleEvent[];
  files: string[];
  battleId: string;
  side: Side;
  tag: string | null;
  failed: boolean;
  working?: boolean;
};

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const str = (v: unknown) => (typeof v === "string" ? v : "");

export function AnswerColumn({ label, events, files, battleId, side, tag, failed, working = false }: Props) {
  const labelId = useId();
  const listId = useId();
  const [open, setOpen] = useState(false);
  const calls = events.filter((e) => e.kind === "tool_call");
  const summary = `Ran ${plural(calls.length, "command")}, made ${plural(files.length, "file")}`;

  return (
    <section className="answer" aria-labelledby={labelId}>
      <div className="answer-head">
        <h2 id={labelId}>{label}</h2>
        {tag && <span className="answer-tag">{tag}</span>}
      </div>
      {events
        .filter((e) => e.kind === "text")
        .map((e) => (
          <p key={e.id} className="answer-text">
            {str(e.payload.text)}
          </p>
        ))}
      {failed && <p className="muted">This answer didn't finish.</p>}
      {working && <p className="muted working">Working…</p>}
      {(calls.length > 0 || files.length > 0) && (
        <>
          <button
            type="button"
            className="summary-toggle"
            aria-expanded={open}
            aria-controls={listId}
            onClick={() => setOpen((o) => !o)}
          >
            <svg
              className={open ? "chev open" : "chev"}
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="m9 6 6 6-6 6" />
            </svg>
            {summary}
          </button>
          {open && (
            <ul id={listId} className="tool-list">
              {calls.map((e) => (
                <li key={e.id}>{str(e.payload.summary) || str(e.payload.tool)}</li>
              ))}
            </ul>
          )}
        </>
      )}
      {files.map((path) =>
        path.toLowerCase().endsWith(".html") ? (
          <FilePreview key={path} battleId={battleId} side={side} path={path} />
        ) : (
          <div key={path} className="file-card">
            <FileRow url={battleFileUrl(battleId, side, path)} path={path} />
          </div>
        ),
      )}
    </section>
  );
}
