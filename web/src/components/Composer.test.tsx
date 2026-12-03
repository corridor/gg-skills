import { render, screen, waitFor, within } from "@testing-library/react";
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
  source_url: `https://github.com/org/${name}`,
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

const categories = { total: 2, categories: [{ name: "coding", count: 2 }] };
const pickerProps = (search = vi.fn().mockResolvedValue(skills)) => ({
  searchSkills: search,
  loadCategories: vi.fn().mockResolvedValue(categories),
});

test("submits the skill chosen in the picker, with harness, model and task", async () => {
  const onSubmit = vi.fn();
  render(<Composer skills={skills} options={options} onSubmit={onSubmit} busy={false} {...pickerProps()} />);
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  const dialog = await screen.findByRole("dialog", { name: "Choose a skill" });
  await userEvent.click(await within(dialog).findByRole("button", { name: /beta/ }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Start battle" }));
  expect(onSubmit).toHaveBeenCalledWith({
    skillId: "s2",
    harness: "claude-code",
    model: "Sonnet 5.5",
    task: "Build X",
  });
});

test("the picker searches by text and filters by category", async () => {
  const search = vi.fn().mockResolvedValue(skills);
  render(
    <Composer skills={skills} options={options} onSubmit={() => {}} busy={false} {...pickerProps(search)} />,
  );
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("button", { name: /All\s*2/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await userEvent.click(
    within(within(dialog).getByRole("group", { name: "Categories" })).getByRole("button", { name: /coding/ }),
  );
  await waitFor(() => expect(search).toHaveBeenLastCalledWith("", "coding", 0, expect.any(AbortSignal)));
  await userEvent.type(within(dialog).getByRole("searchbox"), "gam");
  await waitFor(() => expect(search).toHaveBeenLastCalledWith("gam", "coding", 0, expect.any(AbortSignal)));
  expect(within(dialog).getByRole("link", { name: "Source of alpha on GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/org/alpha",
  );
});

test("Escape closes the picker", async () => {
  render(<Composer skills={skills} options={options} onSubmit={() => {}} busy={false} {...pickerProps()} />);
  await userEvent.click(screen.getByRole("button", { name: /alpha/ }));
  await screen.findByRole("dialog");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
