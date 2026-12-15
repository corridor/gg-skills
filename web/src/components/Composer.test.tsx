import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import * as api from "../api";
import { ApiError, type Options, type Skill } from "../api";
import { keepDraft, markSigningIn, returnedDraft } from "../draft";
import { Composer } from "./Composer";

vi.mock("../api", async (orig) => ({ ...(await orig<typeof import("../api")>()), signIn: vi.fn() }));
afterEach(() => vi.clearAllMocks());

/** Picks a mode from the Mode pill, the way the Harness and Model pills are used. */
async function pickMode(name: string) {
  await userEvent.click(screen.getByTitle("Mode"));
  await userEvent.click(screen.getByRole("option", { name: new RegExp(`^${name}`) }));
}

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
  // the harness and model pills sit in the box's bottom row, as they always have
  expect(screen.getByTitle("Harness")).toHaveTextContent("Claude Code");
  expect(screen.getByTitle("Model")).toHaveTextContent("Sonnet 5.5");
  expect(screen.getByRole("button", { name: "Find skills" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  expect(screen.getByRole("button", { name: "Find skills" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Start →" })).not.toBeInTheDocument();
});

test("a skill picked in the Library opens straight on the prompt", async () => {
  const onSubmit = vi.fn();
  render(<Composer options={options} onSubmit={onSubmit} busy={false} initialSkill={skills[1]} />);
  expect(screen.queryByLabelText("Task")).not.toBeInTheDocument();
  const chosen = screen.getByRole("group", { name: "Chosen skill" });
  expect(chosen).toHaveTextContent("beta");
  expect(within(chosen).getByRole("link", { name: "Source of beta on GitHub" })).toBeInTheDocument();
  expect(within(chosen).getByRole("button", { name: "Change skill" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Start →" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
  expect(onSubmit).toHaveBeenCalledWith({
    skillId: "s2",
    harness: "claude-code",
    model: "Sonnet 5.5",
    task: "Build X",
    mode: "test",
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
  expect(screen.queryByRole("group", { name: "Chosen skill" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Pick a skill" })).toBeDisabled();
  await userEvent.click(within(list).getByRole("button", { name: "Use backslide" }));
  // picking sends nothing: it asks for the prompt to run with the skill, in a box of its own
  expect(onSubmit).not.toHaveBeenCalled();
  expect(screen.getByRole("group", { name: "Chosen skill" })).toHaveTextContent("backslide");
  expect(screen.getByLabelText("Prompt")).toHaveValue("");
  expect(screen.getByLabelText("Prompt")).toHaveFocus();
  expect(screen.getByRole("button", { name: "Start →" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Prompt"), "Ten slides on our Q3 numbers");
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
  expect(onSubmit).toHaveBeenCalledWith(
    expect.objectContaining({ skillId: "s8", task: "Ten slides on our Q3 numbers", mode: "test" }),
  );
});

test("a blind test is the default, and Just use runs the skill alone", async () => {
  const onSubmit = vi.fn();
  render(<Composer options={options} onSubmit={onSubmit} busy={false} initialSkill={skills[0]} />);
  expect(screen.getByTitle("Mode")).toHaveTextContent("Blind test");
  await userEvent.click(screen.getByTitle("Mode"));
  expect(screen.getByRole("option", { name: /^Blind test/ })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("option", { name: /^Just use/ })).toHaveTextContent("One agent, no vote");
  await userEvent.click(screen.getByRole("option", { name: /^Just use/ }));
  expect(screen.getByTitle("Mode")).toHaveTextContent("Just use");
  // nothing on the page changes size with the mode: its explanation lives in the menu only
  expect(screen.queryByText("One agent, no vote")).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
  await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ skillId: "s1", mode: "use" }));
});

test("changing the skill goes back to the suggestions and keeps the prompt", async () => {
  const findSkills = vi.fn().mockResolvedValue([
    { ...skill("s7", "pptx", ""), reason: "" },
    { ...skill("s8", "backslide", ""), reason: "" },
  ]);
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills} />);
  await userEvent.type(screen.getByLabelText("Task"), "Deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  await userEvent.click(await screen.findByRole("button", { name: "Use pptx" }));
  await userEvent.type(screen.getByLabelText("Prompt"), "Ten slides");
  await userEvent.click(screen.getByRole("button", { name: "Change skill" }));
  expect(screen.getByLabelText("Task")).toHaveValue("Deck");
  await userEvent.click(screen.getByRole("button", { name: "Use backslide" }));
  expect(screen.getByRole("group", { name: "Chosen skill" })).toHaveTextContent("backslide");
  expect(screen.getByLabelText("Prompt")).toHaveValue("Ten slides");
  expect(findSkills).toHaveBeenCalledTimes(1);
});

test("says what it's doing while it finds skills", async () => {
  let done: (v: unknown) => void = () => {};
  const findSkills = vi.fn(() => new Promise((resolve) => (done = resolve)));
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills as never} />);
  await userEvent.type(screen.getByLabelText("Task"), "Make a pitch deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(screen.getByRole("status")).toHaveTextContent("Finding relevant skills…");
  done([]);
  expect(await screen.findByText(/No skill fits this task yet/)).toBeInTheDocument();
});

test("finds again once the task changes", async () => {
  const findSkills = vi.fn().mockResolvedValue([{ ...skill("s7", "pptx", ""), reason: "" }]);
  render(<Composer options={options} onSubmit={() => {}} busy={false} findSkills={findSkills} />);
  await userEvent.type(screen.getByLabelText("Task"), "Deck");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  await userEvent.click(await screen.findByRole("button", { name: "Use pptx" }));
  await userEvent.click(screen.getByRole("button", { name: "Change skill" }));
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

test("signed out, you can type, and Find skills keeps the text for after sign-in", async () => {
  const findSkills = vi.fn();
  render(<Composer options={options} onSubmit={() => {}} busy={false} signedOut findSkills={findSkills} />);
  const box = screen.getByLabelText("Task");
  expect(box).toHaveAttribute("placeholder", expect.stringMatching(/Sign in with GitHub/));
  expect(box).not.toHaveAttribute("readonly");
  await userEvent.type(box, "Make a pitch deck\nfor investors");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  expect(findSkills).not.toHaveBeenCalled();
  expect(api.signIn).toHaveBeenCalled();
  markSigningIn();
  expect(returnedDraft()).toMatchObject({ task: "Make a pitch deck\nfor investors", resume: "find" });
});

test("back from sign-in, the text is exactly as it was and the find carries on", async () => {
  keepDraft({ task: "Make a pitch deck\nfor investors", prompt: "", mode: "test", resume: "find" });
  markSigningIn();
  const findSkills = vi.fn().mockResolvedValue([{ ...skill("s7", "pptx", ""), reason: "" }]);
  // StrictMode runs effects twice, as the dev server does: the find must still run once
  render(
    <StrictMode>
      <Composer options={options} onSubmit={() => {}} busy={false} signedIn findSkills={findSkills} />
    </StrictMode>,
  );
  expect(screen.getByLabelText("Task")).toHaveValue("Make a pitch deck\nfor investors");
  expect(await screen.findByRole("button", { name: "Use pptx" })).toBeInTheDocument();
  expect(findSkills).toHaveBeenCalledTimes(1);
  expect(findSkills).toHaveBeenCalledWith("Make a pitch deck\nfor investors");
});

test("back from sign-in but still signed out, the text is there and nothing runs", async () => {
  keepDraft({ task: "Make a pitch deck", prompt: "", mode: "test", resume: "find" });
  markSigningIn();
  const findSkills = vi.fn();
  render(<Composer options={options} onSubmit={() => {}} busy={false} signedOut findSkills={findSkills} />);
  expect(screen.getByLabelText("Task")).toHaveValue("Make a pitch deck");
  expect(findSkills).not.toHaveBeenCalled();
});

test("signed out, a Library skill's prompt and mode come back after sign-in, ready to start", async () => {
  const onSubmit = vi.fn();
  const { unmount } = render(
    <Composer options={options} onSubmit={onSubmit} busy={false} initialSkill={skills[1]} signedOut />,
  );
  await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
  await pickMode("Just use");
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
  expect(onSubmit).not.toHaveBeenCalled();
  expect(api.signIn).toHaveBeenCalled();
  unmount();

  markSigningIn();
  render(<Composer options={options} onSubmit={onSubmit} busy={false} signedIn />);
  expect(screen.getByRole("group", { name: "Chosen skill" })).toHaveTextContent("beta");
  expect(screen.getByLabelText("Prompt")).toHaveValue("Build X");
  expect(screen.getByTitle("Mode")).toHaveTextContent("Just use");
  // starting runs agents and may need consent first, so it waits for the visitor
  expect(onSubmit).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
  expect(onSubmit).toHaveBeenCalledWith(
    expect.objectContaining({ skillId: "s2", task: "Build X", mode: "use" }),
  );
});

test("a skill just picked in the Library wins over a kept draft", () => {
  keepDraft({ task: "Old task", prompt: "Old prompt", mode: "use" });
  markSigningIn();
  render(<Composer options={options} onSubmit={() => {}} busy={false} initialSkill={skills[0]} signedIn />);
  expect(screen.getByRole("group", { name: "Chosen skill" })).toHaveTextContent("alpha");
  expect(screen.getByLabelText("Prompt")).toHaveValue("");
  expect(screen.getByTitle("Mode")).toHaveTextContent("Blind test");
});

describe("running on your own computer", () => {
  const withLocal: Options = {
    ...options,
    local_harnesses: [
      { id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5"] },
      { id: "codex", label: "Codex", models: ["gpt-6.2-sol"] },
    ],
  };
  const health = {
    ok: true,
    name: "gg-login",
    version: "0.2.0",
    allowed: true,
    clis: { claude: { found: true, version: "2.1.345" }, codex: { found: false } },
  };
  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  async function pickWhere(name: string) {
    await userEvent.click(screen.getByTitle("Runs on"));
    await userEvent.click(screen.getByRole("option", { name: new RegExp(`^${name}`) }));
  }

  test("there is no choice when the server offers no local harnesses", () => {
    render(<Composer options={options} onSubmit={() => {}} busy={false} />);
    expect(screen.queryByTitle("Runs on")).not.toBeInTheDocument();
  });

  test("waits for gg-login, then starts a local chat", async () => {
    let reachable = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        if (!reachable) throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(health), { status: 200 });
      }),
    );
    const onSubmit = vi.fn();
    render(<Composer options={withLocal} onSubmit={onSubmit} busy={false} initialSkill={skills[0]} />);
    await pickWhere("Local");
    expect(
      screen.getByText(/gg-login\.mjs \| node --input-type=module - --allow http:\/\/localhost/),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for gg-login");
    // the chosen harness picks which CLI's install commands show
    expect(screen.getByText("npm install -g @anthropic-ai/claude-code")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
    expect(screen.getByRole("button", { name: "Start →" })).toBeDisabled();

    reachable = true;
    expect(
      await screen.findByText("Connected · Claude Code 2.1.345", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start →" }));
    expect(onSubmit).toHaveBeenCalledWith({
      skillId: "s1",
      harness: "claude-code",
      model: "Sonnet 5.5",
      task: "Build X",
      mode: "test",
      billing: "local",
    });
    expect(localStorage.getItem("ggskills.where")).toBe("local");
  });

  test("asks the visitor to allow this site in gg-login", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ ok: true, name: "gg-login", version: "0.2.0", allowed: false }), {
            status: 200,
          }),
      ),
    );
    render(<Composer options={withLocal} onSubmit={() => {}} busy={false} initialSkill={skills[0]} />);
    await pickWhere("Local");
    expect(await screen.findByText("Allow this site in gg-login")).toBeInTheDocument();
    expect(screen.getByText(/hasn't allowed this site yet/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
    expect(screen.getByRole("button", { name: "Start →" })).toBeDisabled();
  });

  test("says when gg-login can't find the chosen CLI", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(health), { status: 200 })),
    );
    render(<Composer options={withLocal} onSubmit={() => {}} busy={false} initialSkill={skills[0]} />);
    await pickWhere("Local");
    await userEvent.click(screen.getByTitle("Harness"));
    await userEvent.click(screen.getByRole("option", { name: /^Codex/ }));
    expect(await screen.findByText("Codex not found")).toBeInTheDocument();
    expect(screen.getByText("npm install -g @openai/codex")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Prompt"), "Build X");
    expect(screen.getByRole("button", { name: "Start →" })).toBeDisabled();
  });
});
