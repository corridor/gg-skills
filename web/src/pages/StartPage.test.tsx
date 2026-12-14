import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { Me, Options, Skill } from "../api";
import * as api from "../api";
import { markSigningIn, returnedDraft } from "../draft";
import { StartPage } from "./StartPage";

vi.mock("../api", async (orig) => ({ ...(await orig<typeof import("../api")>()), signIn: vi.fn() }));

const skill: Skill = {
  id: "s1",
  name: "alpha",
  repo: "org/alpha",
  license: "MIT",
  category: null,
  description: null,
  example_tasks: [],
  stars: 3,
  source_url: "https://github.com/org/alpha",
};
const options: Options = {
  siwc_enabled: false,
  harnesses: [{ id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5"] }],
};

type Reply = { status: number; body?: unknown };
type Handler = (url: string, init?: RequestInit) => Reply;

const json = ({ status, body }: Reply) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status });

function mockApi(onChat: Handler, extra: Record<string, Reply> = {}) {
  const calls: string[] = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.split("?")[0]}`;
    calls.push(key);
    if (key === "POST /api/chats") return json(onChat(url, init));
    if (extra[key]) return json(extra[key]);
    if (key === "GET /api/skill-categories") return json({ status: 200, body: { total: 1, categories: [] } });
    if (key === "POST /api/skills/recommend")
      return json({ status: 200, body: { skills: [{ ...skill, reason: "Fits the task." }] } });
    if (key === "GET /api/options") return json({ status: 200, body: options });
    return json({ status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function renderStart(
  me: Me | null = {
    login: "ann",
    is_admin: false,
    consented: true,
    chatgpt_connected: false,
    chatgpt_welcome_pending: false,
  },
) {
  const ctx = { me, refreshMe: vi.fn(), refreshChats: vi.fn() };
  render(
    <MemoryRouter>
      <Routes>
        <Route element={<Outlet context={ctx} />}>
          <Route index element={<StartPage />} />
          <Route path="c/:id" element={<p>chat page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  return ctx;
}

async function submitTask() {
  await userEvent.type(await screen.findByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  const [firstSkill] = await screen.findAllByRole("button", { name: /^Use / });
  await userEvent.click(firstSkill);
  await userEvent.type(screen.getByLabelText("Prompt"), "Build X with the skill");
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

test("a 401 on submit sends the browser to GitHub sign-in", async () => {
  mockApi(() => ({ status: 401, body: { error: "login_required" } }));
  renderStart(null);
  await submitTask();
  await waitFor(() => expect(api.signIn).toHaveBeenCalled());
  expect(api.GITHUB_LOGIN_URL).toBe("/auth/github/login");
});

test("403 consent_required shows the dialog; I agree posts consent, retries and opens the chat", async () => {
  let attempts = 0;
  const calls = mockApi(
    () =>
      ++attempts === 1
        ? { status: 403, body: { error: "consent_required" } }
        : { status: 201, body: { id: "b9" } },
    { "POST /api/me/consent": { status: 204 } },
  );
  const ctx = renderStart();
  await submitTask();
  const dialog = await screen.findByRole("dialog", { name: "Before your first chat" });
  expect(dialog).toHaveTextContent("Don't paste secrets into your task.");
  expect(dialog).not.toHaveTextContent(/public/i);
  await userEvent.click(screen.getByRole("button", { name: "I agree" }));
  expect(await screen.findByText("chat page")).toBeInTheDocument();
  expect(calls.filter((c) => c.startsWith("POST"))).toEqual([
    "POST /api/skills/recommend",
    "POST /api/chats",
    "POST /api/me/consent",
    "POST /api/chats",
  ]);
  expect(ctx.refreshMe).toHaveBeenCalled();
});

test.each([
  [
    422,
    { error: "moderation", reason: "That asks for something harmful." },
    "That asks for something harmful.",
  ],
  [429, { error: "daily_limit" }, "You've reached today's chat limit."],
  [503, { error: "paused" }, "Chats are paused for today. Please try again tomorrow."],
  [
    503,
    { error: "moderation_unavailable" },
    "Task screening is unavailable right now. Please try again shortly.",
  ],
])("a %i error shows its message inline", async (status, body, message) => {
  mockApi(() => ({ status, body }));
  renderStart();
  await submitTask();
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
});

test("the chat runs the prompt typed after picking the skill, in the mode chosen", async () => {
  let sent: unknown;
  mockApi((_url, init) => {
    sent = JSON.parse(String(init?.body));
    return { status: 201, body: { id: "b7" } };
  });
  renderStart();
  await userEvent.type(await screen.findByLabelText("Task"), "Build X");
  await userEvent.click(screen.getByRole("button", { name: "Find skills" }));
  await userEvent.click(await screen.findByRole("button", { name: "Use alpha" }));
  await userEvent.click(screen.getByTitle("Mode"));
  await userEvent.click(screen.getByRole("option", { name: /^Just use/ }));
  // chats are never made public, so the page doesn't say they are
  expect(screen.queryByText(/public/i)).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Prompt"), "A landing page for my bakery");
  await userEvent.click(screen.getByRole("button", { name: "Start →" }));
  expect(await screen.findByText("chat page")).toBeInTheDocument();
  expect(sent).toEqual({
    skill_id: "s1",
    harness: "claude-code",
    model: "Sonnet 5.5",
    task: "A landing page for my bakery",
    mode: "use",
  });
  // the chat has started: a later sign-in must not bring its text back
  markSigningIn();
  expect(returnedDraft()).toBeNull();
});
