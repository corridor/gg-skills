import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError, type Options, type Skill } from "../api";
import { Composer, findingLine } from "./Composer";

const skill = (id: string, name: string, example: string): Skill => ({
  id,
  name,
  repo: `org/${name}`,
  license: "MIT",
  category: "coding",
  description: "",
  example_tasks: [example],
  stars: 1500,
  source_url: `https://github.com/org/${name}`,
});
const skills = [skill("s1", "alpha", "Alpha example task"), skill("s2", "beta", "Beta example task")];
const options: Options = {
  siwc_enabled: false,
  harnesses: [{ id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5", "Opus 5.5"] }],
};

test("the one button finds skills first and needs a task", async () => {
  render(<Composer options={options} onSubmit={() => {}} busy={false} />);
  expect(screen.getByRole("button", { name: "Find skills" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  expect(screen.getByRole("button", { name: "Find skills" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Start chat/ })).not.toBeInTheDocument();
});

test("starts a chat with a skill picked in the Library", async () => {
  const onSubmit = vi.fn();
  render(<Composer options={options} onSubmit={onSubmit} busy={false} initialSkill={skills[1]} />);
  const list = screen.getByRole("list", { name: "Suggested skills" });
  expect(within(list).getByRole("button", { name: "Use beta" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "Start chat →" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Start chat →" }));
  expect(onSubmit).toHaveBeenCalledWith({
    skillId: "s2",
    harness: "claude-code",
    model: "Sonnet 5.5",
    task: "Build X",
  });
});

test("finds three skills with stars and a fit score, and waits for you to pick one", async () => {
  const pick = (id: string, name: string, reason: string, score: number) => ({
    ...skill(id, name, ""),
    reason,
    score,
  });
  const findSkills = vi
    .fn()
    .mockResolvedValue([
      pick("s7", "pptx", "Builds real slide files.", 8.4),
      pick("s8", "backslide", "Outline to slides.", 7),
      pick("s9", "brainstorming", "Shapes the story.", 5.1),
    ]);
  const onSubmit = vi.fn();
  render(<Composer options={options} onSubmit={onSubmit} busy={false} findSkills={findSkills} />);
  await userEvent.type(screen.getByLabelText("Task"), "Make a pitch deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(findSkills).toHaveBeenCalledWith("Make a pitch deck");
  const list = await screen.findByRole("list", { name: "Suggested skills" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(3);
  expect(within(list).getByText("Builds real slide files.")).toBeInTheDocument();
  expect(within(list).getAllByText("org/pptx · 2k stars on GitHub")).toHaveLength(1);
  expect(
    within(list)
      .getAllByTitle("How well it fits this task, out of 10")
      .map((e) => e.textContent),
  ).toEqual(["8.4/10", "7.0/10", "5.1/10"]);
  // nothing is chosen for you
  for (const name of ["pptx", "backslide", "brainstorming"])
    expect(within(list).getByRole("button", { name: `Use ${name}` })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  expect(screen.getByRole("button", { name: "Pick a skill" })).toBeDisabled();
  await userEvent.click(within(list).getByRole("button", { name: "Use backslide" }));
  expect(within(list).getByRole("button", { name: "Use backslide" })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(screen.getByRole("button", { name: "Start chat →" }));
  expect(onSubmit).toHaveBeenCalledWith(
    expect.objectContaining({ skillId: "s8", task: "Make a pitch deck" }),
  );
});

test("says what it's doing while it finds skills", async () => {
  let done: (v: unknown) => void = () => {};
  const findSkills = vi.fn(() => new Promise((resolve) => (done = resolve)));
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills as never} />);
  await userEvent.type(screen.getByLabelText("Task"), "Make a pitch deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(screen.getByRole("status")).toHaveTextContent("Finding the best skills for “Make a pitch deck”");
  done([]);
  expect(await screen.findByText(/No skill fits this task yet/)).toBeInTheDocument();
});

test("the finding line keeps a long task short", () => {
  const line = findingLine(`Build ${"a very long thing ".repeat(10)}`);
  expect(line.length).toBeLessThan(90);
  expect(line.endsWith("…”")).toBe(true);
});

test("finds again once the task changes", async () => {
  const findSkills = vi.fn().mockResolvedValue([{ ...skill("s7", "pptx", ""), reason: "" }]);
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills} />);
  await userEvent.type(screen.getByLabelText("Task"), "Deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  await userEvent.click(await screen.findByRole("button", { name: "Use pptx" }));
  await screen.findByRole("button", { name: "Start chat →" });
  await userEvent.type(screen.getByLabelText("Task"), " for investors");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(findSkills).toHaveBeenLastCalledWith("Deck for investors");
});

test("explains when the finder can't help", async () => {
  const findSkills = vi.fn().mockRejectedValue(new ApiError(429, { error: "finder_limit" }));
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills} />);
  await userEvent.type(screen.getByLabelText("Task"), "x");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("You've used today's skill finds");
});

test("signed out, the box asks to sign in with GitHub and nothing can be sent", async () => {
  render(<Composer options={options} onSubmit={() => {}} busy={false} signedOut />);
  const box = screen.getByLabelText("Task");
  expect(box).toHaveAttribute("placeholder", expect.stringMatching(/Sign in with GitHub/));
  expect(box).toHaveAttribute("readonly");
  expect(screen.getByRole("button", { name: "Find skills" })).toBeDisabled();
});
