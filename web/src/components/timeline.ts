import type { ChatEvent } from "../rounds";

export type TextItem = { type: "text"; key: string; text: string; streaming: boolean };
export type ToolStatus = "running" | "ok" | "error";
export type ToolItem = {
  type: "tool";
  key: string;
  tool: string;
  summary: string;
  input: Record<string, string>;
  output: string | null;
  status: ToolStatus;
};
export type TimelineItem = TextItem | ToolItem;

const str = (v: unknown) => (typeof v === "string" ? v : "");

function strings(v: unknown): Record<string, string> {
  if (!v || typeof v !== "object" || Array.isArray(v)) return {};
  return Object.fromEntries(
    Object.entries(v).filter((entry): entry is [string, string] => typeof entry[1] === "string"),
  );
}

/** What a step worked on. The tool's own name says nothing next to its verb, so then it's what was looked for. */
/** A path as the repo has it, without the folder the AI worked in. */
const inRepo = (path: string) => path.replace(/^\/workspace\//, "").replace(/^\.\//, "");
/** A command without the shell Codex runs it in. */
const bareCommand = (line: string) => line.replace(/^\/bin\/(?:ba|z)?sh -lc (["'])([\s\S]*)\1$/, "$2");
const summaryOf = (tool: string, summary: string, input: Record<string, string>) =>
  inRepo(
    summary && summary !== tool
      ? bareCommand(summary)
      : (input.pattern ?? input.query ?? input.path ?? input.url ?? ""),
  );

/**
 * A turn's events, in order, as what the answer shows: text blocks (streamed text grows in place until its
 * whole message arrives) and tool steps (a call, then its result). Results pair with calls by call_id; without
 * one, a result closes the earliest call still running.
 */
export function buildTimeline(events: ChatEvent[]): TimelineItem[] {
  const items: TimelineItem[] = [];
  const byCall = new Map<string, ToolItem>();
  const last = () => items[items.length - 1];
  for (const e of events) {
    switch (e.kind) {
      case "text_delta": {
        const prev = last();
        if (prev?.type === "text" && prev.streaming) prev.text += str(e.payload.text);
        else items.push({ type: "text", key: `t${e.id}`, text: str(e.payload.text), streaming: true });
        break;
      }
      case "text": {
        const prev = last();
        const text = str(e.payload.text);
        if (prev?.type === "text" && prev.streaming) {
          prev.text = text;
          prev.streaming = false;
        } else items.push({ type: "text", key: `t${e.id}`, text, streaming: false });
        break;
      }
      case "tool_call": {
        const tool = str(e.payload.tool);
        const item: ToolItem = {
          type: "tool",
          key: `c${e.id}`,
          tool,
          summary: summaryOf(tool, str(e.payload.summary), strings(e.payload.input)),
          input: strings(e.payload.input),
          output: null,
          status: "running",
        };
        const id = str(e.payload.call_id);
        if (id) byCall.set(id, item);
        items.push(item);
        break;
      }
      case "tool_result": {
        const id = str(e.payload.call_id);
        const item =
          (id && byCall.get(id)) ||
          items.find((i): i is ToolItem => i.type === "tool" && i.status === "running");
        if (!item) break;
        item.status = e.payload.is_error ? "error" : "ok";
        item.output = typeof e.payload.output === "string" ? e.payload.output : null;
        break;
      }
      case "done":
      case "error":
        // A turn that ended leaves nothing running or streaming.
        for (const i of items) {
          if (i.type === "text") i.streaming = false;
        }
        break;
    }
  }
  return items;
}

/** Verb for a tool step, across the names Claude Code and Codex use. */
export function toolVerb(tool: string): string {
  const t = tool.toLowerCase();
  if (["bash", "command_execution"].includes(t)) return "Ran";
  if (t === "write") return "Wrote";
  if (["edit", "multiedit", "file_change", "notebookedit"].includes(t)) return "Edited";
  if (t === "read") return "Read";
  if (t === "ls") return "Listed";
  if (["glob", "grep", "web_search", "websearch"].includes(t)) return "Searched";
  if (t === "skill") return "Opened the skill";
  if (t === "webfetch") return "Fetched";
  if (t === "todowrite") return "Planned";
  return tool || "Tool";
}

/** The file in the repo a tool step touched, if it is still there. */
export function touchedFile(item: ToolItem, files: string[]): string | null {
  const candidates = [item.input.file_path, item.input.path, item.summary];
  for (const c of candidates) {
    if (!c) continue;
    const rel = inRepo(c);
    if (files.includes(rel)) return rel;
  }
  return null;
}
