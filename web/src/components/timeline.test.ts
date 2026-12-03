import type { BattleEvent } from "../api";
import { buildTimeline, touchedFile } from "./timeline";

const ev = (id: number, kind: string, payload: Record<string, unknown> = {}): BattleEvent => ({
  id,
  side: "a",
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

test("pairs results with calls by id, or in order for older battles", () => {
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

test("turns plan updates into notes and drops their results", () => {
  const items = buildTimeline([
    ev(1, "tool_call", {
      tool: "update_topic",
      call_id: "u",
      input: { title: "Exploring", summary: "Looking around" },
    }),
    ev(2, "tool_result", { is_error: false, call_id: "u", output: "ok" }),
    ev(3, "tool_call", { tool: "run_shell_command", summary: "ls", call_id: "s" }),
    ev(4, "tool_result", { is_error: false, call_id: "s", output: "a" }),
  ]);
  expect(items.map((i) => i.type)).toEqual(["note", "tool"]);
  expect(items[0]).toMatchObject({ title: "Exploring", text: "Looking around" });
  expect(items[1]).toMatchObject({ status: "ok", output: "a" });
});
