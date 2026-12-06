import { lazy, type ReactElement, Suspense, useId, useState } from "react";
import { fence, langOf } from "./files";
import { useReveal } from "./reveal";
import { Typed, typedRange } from "./Typed";
import { type ToolItem, toolVerb } from "./timeline";

const Markdown = lazy(() => import("./Markdown").then((m) => ({ default: m.Markdown })));

type Props = {
  item: ToolItem;
  file: string | null;
  onOpenFile: (path: string) => void;
  /** Write the line out letter by letter: it appeared while the answer was being written. */
  animate?: boolean;
};

function Chevron({ open }: { open: boolean }) {
  return (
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
  );
}

function Code({ code, lang }: { code: string; lang: string }) {
  return (
    <Suspense fallback={<pre className="tool-pre">{code}</pre>}>
      <Markdown text={fence(code, lang)} />
    </Suspense>
  );
}

/** What a tool call was given, laid out by the shape of its arguments. */
function Input({ input }: { input: Record<string, string> }) {
  const path = input.file_path ?? input.path ?? "";
  // The description is already on the step's line.
  const shown = new Set<string>(["description"]);
  const blocks: ReactElement[] = [];
  const take = (key: string) => {
    shown.add(key);
    return input[key];
  };
  if (input.command) blocks.push(<Code key="command" code={take("command")} lang="bash" />);
  for (const key of ["content", "new_string", "new_str", "patch"]) {
    if (input[key] && !input.old_string) blocks.push(<Code key={key} code={take(key)} lang={langOf(path)} />);
  }
  if (input.old_string && input.new_string) {
    const diff = [
      ...take("old_string")
        .split("\n")
        .map((l) => `- ${l}`),
      ...take("new_string")
        .split("\n")
        .map((l) => `+ ${l}`),
    ].join("\n");
    blocks.push(<Code key="diff" code={diff} lang="diff" />);
  }
  const rest = Object.entries(input).filter(([k]) => !shown.has(k));
  return (
    <>
      {rest.length > 0 && (
        <dl className="tool-args">
          {rest.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {blocks}
    </>
  );
}

export function ToolStep({ item, file, onOpenFile, animate = false }: Props) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const hasDetails = Object.keys(item.input).length > 0 || !!item.output;
  const verb = toolVerb(item.tool);
  const line = `${verb} ${item.summary}`;
  const { shown, ages } = useReveal(line, animate);
  const written = shown >= line.length;
  return (
    <li className={`tool-step ${item.status}`}>
      <div className="tool-line">
        <button
          type="button"
          className="tool-toggle"
          aria-expanded={hasDetails ? open : undefined}
          aria-controls={hasDetails ? detailsId : undefined}
          aria-label={line}
          disabled={!hasDetails}
          onClick={() => setOpen((o) => !o)}
        >
          <Chevron open={open} />
          <span className="tool-verb">{typedRange(line, shown, ages, 0, verb.length + 1)}</span>
          <code className="tool-summary">{typedRange(line, shown, ages, verb.length + 1)}</code>
          {item.status === "error" && written && <span className="tool-failed">failed</span>}
        </button>
        {file && written && (
          <button type="button" className="tool-open" onClick={() => onOpenFile(file)}>
            Open
          </button>
        )}
      </div>
      {item.input.description && (
        <p className="tool-why">
          <Typed text={item.input.description} animate={animate} />
        </p>
      )}
      {open && hasDetails && (
        <div id={detailsId} className="tool-details">
          <Input input={item.input} />
          {item.output && (
            <div className="tool-output">
              <span className="tool-label">{item.status === "error" ? "Error" : "Output"}</span>
              <pre className="tool-pre">{item.output}</pre>
            </div>
          )}
        </div>
      )}
    </li>
  );
}
