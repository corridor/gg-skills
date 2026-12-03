import { lazy, Suspense, useId, useMemo, useState } from "react";
import type { BattleEvent } from "../api";
import { fileKind } from "./files";
import { ToolStep } from "./ToolStep";
import { buildTimeline, type TimelineItem, type ToolItem, touchedFile } from "./timeline";

// The renderer (markdown, KaTeX, highlighting) is most of the bundle, so it loads with the first answer.
const Markdown = lazy(() => import("./Markdown").then((m) => ({ default: m.Markdown })));

type Props = {
  label: "Answer A" | "Answer B";
  events: BattleEvent[];
  files: string[];
  tag: string | null;
  failed: boolean;
  working?: boolean;
  openFile?: string | null;
  onOpenFile: (path: string) => void;
};

// A run of tool steps longer than this shows its latest steps and folds the rest.
const VISIBLE_STEPS = 4;

type Block =
  | { type: "text"; item: Extract<TimelineItem, { type: "text" }> }
  | { type: "note"; item: Extract<TimelineItem, { type: "note" }> }
  | { type: "tools"; items: ToolItem[] };

function blocks(items: TimelineItem[]): Block[] {
  const out: Block[] = [];
  for (const item of items) {
    const prev = out[out.length - 1];
    if (item.type === "tool") {
      if (prev?.type === "tools") prev.items.push(item);
      else out.push({ type: "tools", items: [item] });
    } else if (item.type === "note") out.push({ type: "note", item });
    else out.push({ type: "text", item });
  }
  return out;
}

function ToolGroup({
  items,
  files,
  onOpenFile,
}: {
  items: ToolItem[];
  files: string[];
  onOpenFile: (p: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const hidden = expanded ? 0 : Math.max(0, items.length - VISIBLE_STEPS);
  return (
    <div className="tool-group">
      {hidden > 0 && (
        <button type="button" className="tool-more" onClick={() => setExpanded(true)}>
          {`Show ${hidden} earlier step${hidden === 1 ? "" : "s"}`}
        </button>
      )}
      <ul className="tool-steps">
        {items.slice(hidden).map((item) => (
          <ToolStep key={item.key} item={item} file={touchedFile(item, files)} onOpenFile={onOpenFile} />
        ))}
      </ul>
    </div>
  );
}

function FileIcon({ path }: { path: string }) {
  const kind = fileKind(path);
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {kind === "html" ? (
        <>
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M3 9h18" />
        </>
      ) : kind === "image" || kind === "svg" ? (
        <>
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <circle cx="9" cy="10" r="2" />
          <path d="m21 16-5-5-9 9" />
        </>
      ) : (
        <>
          <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" />
          <path d="M14 3v6h6" />
        </>
      )}
    </svg>
  );
}

export function AnswerColumn({
  label,
  events,
  files,
  tag,
  failed,
  working = false,
  openFile,
  onOpenFile,
}: Props) {
  const labelId = useId();
  const items = useMemo(() => buildTimeline(events), [events]);
  const streaming = working && items.some((i) => i.type === "text" && i.streaming);

  return (
    <section className="answer" aria-labelledby={labelId} aria-busy={working}>
      <div className="answer-head">
        <h2 id={labelId}>{label}</h2>
        {tag && <span className="answer-tag">{tag}</span>}
      </div>
      {blocks(items).map((b) =>
        b.type === "note" ? (
          <div key={b.item.key} className="answer-note">
            {b.item.title && <strong>{b.item.title}</strong>}
            {b.item.text && <p>{b.item.text}</p>}
          </div>
        ) : b.type === "text" ? (
          <div
            key={b.item.key}
            className={b.item.streaming && working ? "answer-text streaming" : "answer-text"}
          >
            <Suspense fallback={<p className="answer-plain">{b.item.text}</p>}>
              <Markdown text={b.item.text} />
            </Suspense>
          </div>
        ) : (
          <ToolGroup key={b.items[0].key} items={b.items} files={files} onOpenFile={onOpenFile} />
        ),
      )}
      {failed && <p className="muted">This answer didn't finish.</p>}
      {working && !streaming && (
        <p className="muted working">
          <span className="tool-spinner" aria-hidden="true" /> Working…
        </p>
      )}
      {files.length > 0 && (
        <div className="file-list">
          <span className="tool-label">{`${files.length} file${files.length === 1 ? "" : "s"}`}</span>
          <ul className="file-items">
            {files.map((path) => (
              <li key={path}>
                <button
                  type="button"
                  className={openFile === path ? "file-chip active" : "file-chip"}
                  aria-pressed={openFile === path}
                  onClick={() => onOpenFile(path)}
                >
                  <FileIcon path={path} />
                  <span>{path}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
