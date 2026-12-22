import { lazy, memo, Suspense, useMemo, useRef, useState } from "react";
import type { ChatEvent } from "../rounds";
import { useReveal } from "./reveal";
import { ToolStep } from "./ToolStep";
import { PrismSweep } from "./Typed";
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
}: {
  item: TextItem;
  animate: boolean;
  commentary: boolean;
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
            {cut > 0 && <SettledMarkdown text={visible.slice(0, cut)} />}
            <Markdown text={visible.slice(cut)} tail={ages} />
          </>
        ) : (
          <Markdown text={visible} />
        )}
      </Suspense>
    </div>
  );
}

type Props = {
  events: ChatEvent[];
  /** The repo's files, so a step can open the one it touched. */
  files: string[];
  working?: boolean;
  /** Why the turn went wrong, when it did. */
  problem?: string | null;
  onOpenFile: (path: string) => void;
};

// A run of tool steps longer than this shows its latest steps and folds the rest.
const VISIBLE_STEPS = 4;

type Block = { type: "text"; item: TextItem } | { type: "tools"; items: ToolItem[] };

function blocks(items: TimelineItem[]): Block[] {
  const out: Block[] = [];
  for (const item of items) {
    const prev = out[out.length - 1];
    if (item.type === "text") out.push({ type: "text", item });
    else if (prev?.type === "tools") prev.items.push(item);
    else out.push({ type: "tools", items: [item] });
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

/** The AI's answer to one message, as it's written: its text and the steps it took. */
export function AnswerColumn({ events, files, working = false, problem, onOpenFile }: Props) {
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

  return (
    <section className="answer" aria-label="Answer" aria-busy={working}>
      {blocks(items).map((b) =>
        b.type === "text" ? (
          <AnswerText
            key={b.item.key}
            item={b.item}
            animate={fresh(b.item.key)}
            commentary={items.indexOf(b.item) < lastTool}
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
      {problem && <p className="answer-problem">{problem}</p>}
    </section>
  );
}
