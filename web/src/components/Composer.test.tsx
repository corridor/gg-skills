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
  siwc_enabled: false,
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

test("typing in the skill search calls the API with the query, debounced", async () => {
  const found = skill("s3", "gamma", "Gamma example task");
  const onSearch = vi.fn().mockResolvedValue([found]);
  render(<Composer skills={skills} options={options} onSubmit={() => {}} busy={false} onSearch={onSearch} />);
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  await userEvent.type(screen.getByRole("searchbox"), "gam");
  expect(await screen.findByRole("option", { name: /gamma/ })).toBeInTheDocument();
  expect(onSearch).toHaveBeenCalledTimes(1);
  expect(onSearch).toHaveBeenCalledWith("gam", expect.any(AbortSignal));
  expect(screen.queryByRole("option", { name: /alpha/ })).not.toBeInTheDocument();
});

test("a skill picked from search results stays chosen", async () => {
  const onSubmit = vi.fn();
  const onSearch = vi.fn().mockResolvedValue([skill("s3", "gamma", "g")]);
  render(<Composer skills={skills} options={options} onSubmit={onSubmit} busy={false} onSearch={onSearch} />);
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  await userEvent.type(screen.getByRole("searchbox"), "gam");
  await userEvent.click(await screen.findByRole("option", { name: /gamma/ }));
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Start battle" }));
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ skillId: "s3" }));
});
