import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Options, Skill } from "../api";
import { Composer } from "./Composer";

const alpha: Skill = {
  id: "s1",
  name: "alpha",
  repo: "org/alpha",
  license: "MIT",
  category: null,
  description: null,
  example_tasks: [],
  stars: 0,
  source_url: "https://github.com/org/alpha",
};
const findSkills = vi.fn().mockResolvedValue([{ ...alpha, reason: "" }]);

const options: Options = {
  siwc_enabled: true,
  harnesses: [
    { id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5"] },
    { id: "codex", label: "Codex", models: ["codex-test"] },
  ],
};

async function selectCodex() {
  await userEvent.click(screen.getByRole("button", { name: "Claude Code" }));
  await userEvent.click(screen.getByRole("option", { name: "Codex" }));
}

test("shows ChatGPT sign-in for Codex while disconnected", async () => {
  render(
    <Composer
      findSkills={findSkills}
      options={options}
      chatgptConnected={false}
      onSubmit={vi.fn()}
      busy={false}
    />,
  );
  expect(screen.queryByRole("link", { name: "Continue with ChatGPT" })).toBeNull();
  await selectCodex();
  expect(screen.getByRole("link", { name: "Continue with ChatGPT" })).toHaveAttribute(
    "href",
    "/auth/chatgpt/login",
  );
});

test("hides ChatGPT sign-in when disabled", async () => {
  render(
    <Composer
      findSkills={findSkills}
      options={{ ...options, siwc_enabled: false }}
      chatgptConnected={false}
      onSubmit={vi.fn()}
      busy={false}
    />,
  );
  await selectCodex();
  expect(screen.queryByRole("link", { name: "Continue with ChatGPT" })).toBeNull();
});

test("defaults to ChatGPT billing and can switch to Corridor", async () => {
  const submit = vi.fn();
  render(
    <Composer findSkills={findSkills} options={options} chatgptConnected onSubmit={submit} busy={false} />,
  );
  await selectCodex();
  const pill = screen.getByRole("button", { name: "Using ChatGPT plan" });
  expect(pill).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("link", { name: "Manage usage" })).toHaveAttribute(
    "href",
    "https://chatgpt.com/settings/usage",
  );
  await userEvent.type(screen.getByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  const [firstSkill] = await screen.findAllByRole("button", { name: /^Use / });
  await userEvent.click(firstSkill);
  await userEvent.type(screen.getByLabelText("Prompt"), "Build X with it");
  const start = screen.getByRole("button", { name: "Start →" });
  await userEvent.click(start);
  expect(submit).toHaveBeenLastCalledWith(expect.objectContaining({ billing: "chatgpt" }));

  await userEvent.click(pill);
  expect(pill).toHaveAttribute("aria-pressed", "false");
  await userEvent.click(start);
  expect(submit).toHaveBeenLastCalledWith(expect.objectContaining({ billing: "corridor" }));
});
