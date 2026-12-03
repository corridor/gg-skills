import type { BattleEvent } from "../api";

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
/** The agent's own note on what it is doing (Gemini's update_topic), shown as prose rather than a tool step. */
export type NoteItem = { type: "note"; key: string; title: string; text: string };
export type TimelineItem = TextItem | ToolItem | NoteItem;

const NOTE_TOOLS = new Set(["update_topic"]);

const str = (v: unknown) => (typeof v === "string" ? v : "");

function strings(v: unknown): Record<string, string> {
  if (!v || typeof v !== "object" || Array.isArray(v)) return {};
  return Object.fromEntries(
    Object.entries(v).filter((entry): entry is [string, string] => typeof entry[1] === "string"),
  );
}

/**
 * One side's events, in order, as what the answer shows: text blocks (streamed text grows in place until its
 * whole message arrives) and tool steps (a call, then its result). Results pair with calls by call_id; older
 * battles have none, so a result then closes the earliest call still running.
 */
export function buildTimeline(events: BattleEvent[]): TimelineItem[] {
  const items: TimelineItem[] = [];
  const byCall = new Map<string, ToolItem>();
  const noteCalls = new Set<string>();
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
        if (NOTE_TOOLS.has(tool)) {
          const input = strings(e.payload.input);
          const id = str(e.payload.call_id);
          if (id) noteCalls.add(id);
          if (input.title || input.summary)
            items.push({
              type: "note",
              key: `n${e.id}`,
              title: input.title ?? "",
              text: input.summary ?? "",
            });
          break;
        }
        const item: ToolItem = {
          type: "tool",
          key: `c${e.id}`,
          tool,
          summary: str(e.payload.summary) || tool,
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
        if (id && noteCalls.has(id)) break;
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

/** Verb for a tool step, across Claude Code, Codex and Gemini CLI tool names. */
export function toolVerb(tool: string): string {
  const t = tool.toLowerCase();
  if (["bash", "command_execution", "run_shell_command", "shell"].includes(t)) return "Ran";
  if (["write", "write_file", "create_file"].includes(t)) return "Wrote";
  if (["edit", "multiedit", "replace", "file_change", "apply_patch", "notebookedit"].includes(t))
    return "Edited";
  if (["read", "read_file", "read_many_files", "view"].includes(t)) return "Read";
  if (["glob", "grep", "list_directory", "ls", "search_file_content", "web_search", "websearch"].includes(t))
    return "Searched";
  if (["webfetch", "web_fetch"].includes(t)) return "Fetched";
  if (["todowrite", "write_todos"].includes(t)) return "Planned";
  return tool || "Tool";
}

/** The workspace-relative file a tool step touched, if it is one the answer made. */
export function touchedFile(item: ToolItem, files: string[]): string | null {
  const candidates = [item.input.file_path, item.input.path, item.input.absolute_path, item.summary];
  for (const c of candidates) {
    if (!c) continue;
    const rel = c.replace(/^\/workspace\//, "").replace(/^\.\//, "");
    if (files.includes(rel)) return rel;
  }
  return null;
}
