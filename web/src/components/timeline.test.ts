import type { ChatEvent } from "../rounds";
import { buildTimeline, toolVerb, touchedFile } from "./timeline";

const ev = (id: number, kind: string, payload: Record<string, unknown> = {}): ChatEvent => ({
  id,
  turn: 1,
  kind,
  payload,
});

test("joins streamed text and lets the whole message replace it", () => {
  const items = buildTimeline([ev(1, "text_delta", { text: "# Ti" }), ev(2, "text_delta", { text: "tle" })]);
  expect(items).toEqual([{ type: "text", key: "t1", text: "# Title", streaming: true }]);
  const done = buildTimeline([
    ev(1, "text_delta", { text: "# Ti" }),
    ev(2, "text", { text: "# Title\n" }),
    ev(3, "text_delta", { text: "Next" }),
  ]);
  expect(done.map((i) => i.type === "text" && [i.text, i.streaming])).toEqual([
    ["# Title\n", false],
    ["Next", true],
  ]);
});

test("pairs results with calls by id, or in order without one", () => {
  const items = buildTimeline([
    ev(1, "tool_call", { tool: "Bash", summary: "a", call_id: "x" }),
    ev(2, "tool_call", { tool: "Bash", summary: "b", call_id: "y" }),
    ev(3, "tool_result", { is_error: true, call_id: "y", output: "boom" }),
    ev(4, "tool_call", { tool: "Read", summary: "c" }),
    ev(5, "tool_result", { is_error: false }),
  ]);
  expect(items.map((i) => i.type === "tool" && [i.summary, i.status, i.output])).toEqual([
    ["a", "ok", null],
    ["b", "error", "boom"],
    ["c", "running", null],
  ]);
});

test("a step says what it looked for rather than its tool's name twice", () => {
  const items = buildTimeline([
    ev(1, "tool_call", { tool: "Grep", summary: "Grep", input: { pattern: "flags" } }),
    ev(2, "tool_call", { tool: "Skill", summary: "Skill", input: {} }),
    ev(3, "tool_call", { tool: "Bash", summary: "pytest -q", input: { command: "pytest -q" } }),
    ev(4, "tool_call", { tool: "command_execution", summary: "/bin/zsh -lc 'ls tests'", input: {} }),
  ]);
  expect(items.map((i) => i.type === "tool" && [toolVerb(i.tool), i.summary])).toEqual([
    ["Searched", "flags"],
    ["Opened the skill", ""],
    ["Ran", "pytest -q"],
    ["Ran", "ls tests"],
  ]);
});

test("an ended turn stops streaming", () => {
  const items = buildTimeline([ev(1, "text_delta", { text: "cut" }), ev(2, "error", { message: "x" })]);
  expect(items[0]).toMatchObject({ streaming: false });
});

test("finds the file a step touched", () => {
  const [item] = buildTimeline([
    ev(1, "tool_call", { tool: "Write", summary: "x", input: { file_path: "/workspace/a/b.md" } }),
  ]);
  expect(item.type === "tool" && touchedFile(item, ["a/b.md"])).toBe("a/b.md");
  expect(item.type === "tool" && touchedFile(item, ["other.md"])).toBeNull();
});
