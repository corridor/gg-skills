import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Options, Skill } from "../api";
import { Composer } from "./Composer";

const skill = (id: string, name: string, example: string): Skill => ({
  id,
  name,
  repo: `org/${name}`,
  license: "MIT",
  category: "coding",
  description: "",
  example_tasks: [example],
});
const skills = [skill("s1", "alpha", "Alpha example task"), skill("s2", "beta", "Beta example task")];
const options: Options = {
  harnesses: [{ id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5", "Opus 5.5"] }],
};

test("send is disabled until a task is typed", async () => {
  render(<Composer skills={skills} options={options} onSubmit={() => {}} busy={false} />);
  expect(screen.getByRole("button", { name: "Start battle" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  expect(screen.getByRole("button", { name: "Start battle" })).toBeEnabled();
});

test("clicking an example fills the task", async () => {
  render(<Composer skills={skills} options={options} onSubmit={() => {}} busy={false} />);
  await userEvent.click(screen.getByRole("button", { name: "Alpha example task" }));
  expect(screen.getByLabelText("Task")).toHaveValue("Alpha example task");
});

test("submits chosen skill, harness, model and task", async () => {
  const onSubmit = vi.fn();
  render(<Composer skills={skills} options={options} onSubmit={onSubmit} busy={false} />);
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  await userEvent.click(screen.getByRole("option", { name: /beta/ }));
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Start battle" }));
  expect(onSubmit).toHaveBeenCalledWith({
    skillId: "s2",
    harness: "claude-code",
    model: "Sonnet 5.5",
    task: "Build X",
  });
});
