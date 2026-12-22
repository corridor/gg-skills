import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ChatEvent } from "../rounds";
import { AnswerColumn } from "./AnswerColumn";

const ev = (id: number, kind: string, payload: Record<string, unknown>): ChatEvent => ({
  id,
  turn: 1,
  kind,
  payload,
});

const base = { onOpenFile: () => {} };

test("shows text and tool steps in order, with inputs and output on demand", async () => {
  const events = [
    ev(1, "text", { text: "First paragraph." }),
    ev(2, "tool_call", { tool: "Bash", summary: "ls", call_id: "t1", input: { command: "ls -la" } }),
    ev(3, "tool_result", { is_error: false, call_id: "t1", output: "index.html" }),
    ev(4, "text", { text: "Second paragraph." }),
  ];
  render(<AnswerColumn {...base} events={events} files={[]} />);
  const paras = (await screen.findAllByText(/paragraph\./)).map((p) => p.textContent);
  expect(paras).toEqual(["First paragraph.", "Second paragraph."]);
  const step = screen.getByRole("button", { name: /Ran ls/ });
  expect(step).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText("failed")).not.toBeInTheDocument();
  await userEvent.click(step);
  expect(step).toHaveAttribute("aria-expanded", "true");
  expect(await screen.findByText("ls -la")).toBeInTheDocument();
  expect(screen.getByText("index.html")).toBeInTheDocument();
});

test("streams text in place and folds long runs of steps", async () => {
  const calls = Array.from({ length: 6 }, (_, i) =>
    ev(10 + i, "tool_call", { tool: "Bash", summary: `step ${i}`, call_id: `c${i}` }),
  );
  const events = [ev(1, "text_delta", { text: "Hel" }), ev(2, "text_delta", { text: "lo" }), ...calls];
  render(<AnswerColumn {...base} events={events} files={[]} working />);
  expect(await screen.findByText("Hello")).toBeInTheDocument();
  expect(screen.queryByText("step 0")).not.toBeInTheDocument();
  expect(screen.getByText("step 5")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Show 2 earlier steps" }));
  expect(screen.getByText("step 0")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: /^Ran step/ })).toHaveLength(6);
});

test("a step opens the file it wrote", async () => {
  const opened: string[] = [];
  const events = [
    ev(1, "tool_call", {
      tool: "Write",
      summary: "/workspace/index.html",
      call_id: "w",
      input: { file_path: "/workspace/index.html", content: "<h1>hi</h1>" },
    }),
    ev(2, "tool_result", { is_error: false, call_id: "w", output: "" }),
  ];
  render(<AnswerColumn events={events} files={["index.html"]} onOpenFile={(p) => opened.push(p)} />);
  expect(screen.getByRole("button", { name: "Wrote index.html" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Open" }));
  expect(opened).toEqual(["index.html"]);
});

test("says it is working, and what went wrong", () => {
  const { rerender } = render(<AnswerColumn {...base} events={[]} files={[]} working />);
  expect(screen.getByText("Thinking", { selector: ".sr-only" })).toBeInTheDocument();
  rerender(<AnswerColumn {...base} events={[]} files={[]} problem="You've hit your limit." />);
  expect(screen.getByText("You've hit your limit.")).toBeInTheDocument();
});

test("a failed step says so, and text before a later step is quieter commentary", async () => {
  const events = [
    ev(1, "text", { text: "Let me look." }),
    ev(2, "tool_call", { tool: "Bash", summary: "cat x", call_id: "t1", input: { command: "cat x" } }),
    ev(3, "tool_result", { is_error: true, call_id: "t1", output: "No such file" }),
    ev(4, "text", { text: "The file is missing." }),
  ];
  render(<AnswerColumn {...base} events={events} files={[]} />);
  expect(screen.getByText("failed")).toBeInTheDocument();
  expect((await screen.findByText("Let me look.")).closest(".answer-text")).toHaveClass("commentary");
  expect(screen.getByText("The file is missing.").closest(".answer-text")).not.toHaveClass("commentary");
});
