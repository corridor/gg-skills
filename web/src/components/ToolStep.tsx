import { lazy, type ReactElement, Suspense, useId, useState } from "react";
import { fence, langOf } from "./files";
import { type ToolItem, toolVerb } from "./timeline";

const Markdown = lazy(() => import("./Markdown").then((m) => ({ default: m.Markdown })));

type Props = { item: ToolItem; file: string | null; onOpenFile: (path: string) => void };

function StatusIcon({ status }: { status: ToolItem["status"] }) {
  if (status === "running") return <span className="tool-spinner" role="img" aria-label="Running" />;
  return (
    <svg
      className={`tool-status ${status}`}
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      role="img"
      aria-label={status === "ok" ? "Succeeded" : "Failed"}
    >
      {status === "ok" ? <path d="m5 12 5 5 9-10" /> : <path d="M6 6l12 12M18 6 6 18" />}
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

export function ToolStep({ item, file, onOpenFile }: Props) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const hasDetails = Object.keys(item.input).length > 0 || !!item.output;
  return (
    <li className={`tool-step ${item.status}`}>
      <div className="tool-line">
        <button
          type="button"
          className="tool-toggle"
          aria-expanded={hasDetails ? open : undefined}
          aria-controls={hasDetails ? detailsId : undefined}
          disabled={!hasDetails}
          onClick={() => setOpen((o) => !o)}
        >
          <StatusIcon status={item.status} /> <span className="tool-verb">{toolVerb(item.tool)}</span>{" "}
          <code className="tool-summary">{item.summary}</code>
        </button>
        {file && (
          <button type="button" className="tool-open" onClick={() => onOpenFile(file)}>
            Open
          </button>
        )}
      </div>
      {item.input.description && <p className="tool-why">{item.input.description}</p>}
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
