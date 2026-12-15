import { lazy, memo, Suspense, useId, useMemo, useRef, useState } from "react";
import type { ChatEvent } from "../api";
import { fileKind } from "./files";
import type { FileRefs } from "./Markdown";
import { useReveal } from "./reveal";
import { ToolStep } from "./ToolStep";
import { PrismSweep, Typed } from "./Typed";
import { buildTimeline, type TextItem, type TimelineItem, type ToolItem, touchedFile } from "./timeline";

// The renderer (markdown, KaTeX, highlighting) is most of the bundle, so it loads with the first answer.
const Markdown = lazy(() => import("./Markdown").then((m) => ({ default: m.Markdown })));
// The settled part of an answer being written only re-renders when it grows.
const SettledMarkdown = memo(Markdown);

/**
 * Where to split text being written, at or before `limit`: the last blank line that isn't inside a code fence or a
 * math block, so the part before it can render once and only the paragraph being written re-renders each frame.
 */
export function settledCut(text: string, limit: number): number {
  let cut = 0;
  let at = text.indexOf("\n\n");
  while (at !== -1 && at + 2 <= limit) {
    const before = text.slice(0, at);
    const fences = before.split("```").length - 1;
    const maths = before.split("$$").length - 1;
    if (fences % 2 === 0 && maths % 2 === 0) cut = at + 2;
    at = text.indexOf("\n\n", at + 2);
  }
  return cut;
}

function AnswerText({
  item,
  animate,
  commentary,
  refs,
}: {
  item: TextItem;
  animate: boolean;
  commentary: boolean;
  refs?: FileRefs;
}) {
  const { shown, ages } = useReveal(item.text, animate);
  const visible = item.text.slice(0, shown);
  const writing = shown < item.text.length || ages.length > 0;
  const cut = writing ? settledCut(visible, shown - ages.length) : 0;
  return (
    <div className={commentary ? "answer-text commentary" : "answer-text"}>
      <Suspense fallback={<p className="answer-plain">{visible}</p>}>
        {writing ? (
          <>
            {cut > 0 && <SettledMarkdown text={visible.slice(0, cut)} files={refs} />}
            <Markdown text={visible.slice(cut)} files={refs} tail={ages} />
          </>
        ) : (
          <Markdown text={visible} files={refs} />
        )}
      </Suspense>
    </div>
  );
}

type Props = {
  label: "Answer" | "Answer A" | "Answer B";
  events: ChatEvent[];
  files: string[];
  /** Whether this column lists the answer's files; a chat with follow-ups lists them under its latest turn only. */
  listFiles?: boolean;
  tag: string | null;
  failed: boolean;
  working?: boolean;
  openFile?: string | null;
  onOpenFile: (path: string) => void;
  /** Where the browser loads one of this answer's files, for showing its images. */
  fileUrl?: (path: string) => string;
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
  fresh,
}: {
  items: ToolItem[];
  files: string[];
  onOpenFile: (p: string) => void;
  fresh: (key: string) => boolean;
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
          <ToolStep
            key={item.key}
            item={item}
            file={touchedFile(item, files)}
            onOpenFile={onOpenFile}
            animate={fresh(item.key)}
          />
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

const isPicture = (path: string) => {
  const kind = fileKind(path);
  return kind === "image" || kind === "svg";
};

/** The answer's pictures its text doesn't already show, as thumbnails: charts it saved but didn't mention. */
function ImageStrip({
  paths,
  url,
  onOpen,
}: {
  paths: string[];
  url: (p: string) => string;
  onOpen: (p: string) => void;
}) {
  if (paths.length === 0) return null;
  return (
    <ul className="image-strip" aria-label="Images">
      {paths.map((path) => (
        <li key={path}>
          <button type="button" aria-label={`Open ${path}`} title={path} onClick={() => onOpen(path)}>
            <img src={url(path)} alt="" loading="lazy" />
          </button>
        </li>
      ))}
    </ul>
  );
}

export function AnswerColumn({
  label,
  events,
  files,
  listFiles = true,
  tag,
  failed,
  working = false,
  openFile,
  onOpenFile,
  fileUrl,
}: Props) {
  const labelId = useId();
  const items = useMemo(() => buildTimeline(events), [events]);
  // What was already there when the answer opened shows at once; what arrives while it is being written is typed.
  const seen = useRef<Set<string> | null>(null);
  if (seen.current === null) seen.current = new Set(items.map((i) => i.key));
  const initial = seen.current;
  const fresh = (key: string) => working && !initial.has(key);
  // Text the agent wrote before a later tool step is its running commentary, shown a step quieter.
  let lastTool = -1;
  items.forEach((item, i) => {
    if (item.type === "tool") lastTool = i;
  });
  const refs = useMemo<FileRefs | undefined>(
    () => (fileUrl ? { files, url: fileUrl, open: onOpenFile } : undefined),
    [files, fileUrl, onOpenFile],
  );
  const unshown = useMemo(() => {
    const text = items.map((i) => (i.type === "text" ? i.text : "")).join("\n");
    return files.filter((f) => isPicture(f) && !text.includes(f.split("/").pop() ?? f));
  }, [items, files]);

  return (
    <section className="answer" aria-labelledby={labelId} aria-busy={working}>
      <div className="answer-head">
        <h2 id={labelId}>{label}</h2>
        {tag && <span className="answer-tag">{tag}</span>}
      </div>
      {blocks(items).map((b) =>
        b.type === "note" ? (
          <div key={b.item.key} className="answer-note">
            {b.item.title && (
              <strong>
                <Typed text={b.item.title} animate={fresh(b.item.key)} />
              </strong>
            )}
            {b.item.text && (
              <p>
                <Typed text={b.item.text} animate={fresh(b.item.key)} />
              </p>
            )}
          </div>
        ) : b.type === "text" ? (
          <AnswerText
            key={b.item.key}
            item={b.item}
            animate={fresh(b.item.key)}
            commentary={items.indexOf(b.item) < lastTool}
            refs={refs}
          />
        ) : (
          <ToolGroup
            key={b.items[0].key}
            items={b.items}
            files={files}
            onOpenFile={onOpenFile}
            fresh={fresh}
          />
        ),
      )}
      {working && (
        // Under the newest text, like the last line of a reply still being written.
        <p className="thinking" role="status">
          <PrismSweep text="Thinking" />
        </p>
      )}
      {failed && <p className="muted">This answer didn't finish.</p>}
      {listFiles && fileUrl && !working && <ImageStrip paths={unshown} url={fileUrl} onOpen={onOpenFile} />}
      {listFiles && files.length > 0 && (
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
