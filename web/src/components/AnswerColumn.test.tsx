import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { BattleEvent } from "../api";
import { AnswerColumn } from "./AnswerColumn";

const ev = (id: number, kind: string, payload: Record<string, unknown>): BattleEvent => ({
  id,
  side: "a",
  turn: 1,
  kind,
  payload,
});

const events = [
  ev(1, "text", { text: "First paragraph." }),
  ev(2, "tool_call", { tool: "Bash", summary: "ls" }),
  ev(3, "tool_call", { tool: "Write", summary: "write index.html" }),
  ev(4, "text", { text: "Second paragraph." }),
  ev(5, "tool_call", { tool: "Bash", summary: "open it" }),
  ev(6, "tool_call", { tool: "Bash", summary: "done" }),
];
const base = { label: "Answer A", side: "a", battleId: "b1", tag: null, failed: false } as const;

test("summarises commands and files, and renders text in order", async () => {
  render(<AnswerColumn {...base} events={events} files={["index.html", "notes.txt"]} />);
  const paras = screen.getAllByText(/paragraph\./).map((p) => p.textContent);
  expect(paras).toEqual(["First paragraph.", "Second paragraph."]);
  const toggle = screen.getByRole("button", { name: "Ran 4 commands, made 2 files" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText("write index.html")).not.toBeInTheDocument();
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("write index.html")).toBeInTheDocument();
});

test("previews only html files in a sandboxed iframe and links the rest", () => {
  render(<AnswerColumn {...base} events={[]} files={["index.html", "notes.txt"]} />);
  const frame = screen.getByTitle("Preview of index.html");
  expect(frame).toHaveAttribute("sandbox", "allow-scripts");
  expect(frame).toHaveAttribute("src", "/api/battles/b1/files/a/index.html");
  expect(screen.queryByTitle("Preview of notes.txt")).not.toBeInTheDocument();
  const links = screen.getAllByRole("link", { name: "Open" });
  expect(links).toHaveLength(2);
  expect(links[1]).toHaveAttribute("href", "/api/battles/b1/files/a/notes.txt");
});

test("shows the tag and working state", () => {
  render(<AnswerColumn {...base} events={[]} files={[]} tag="no skill" working />);
  expect(screen.getByText("no skill")).toBeInTheDocument();
  expect(screen.getByText("Working…")).toBeInTheDocument();
});
