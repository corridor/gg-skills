import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { Me } from "../api";
import type { Chat, ChatEvent, ChatStatus, Files, Problem, Result, Round, Run, TestResult } from "../rounds";
import * as rounds from "../rounds";
import { RoundPage } from "./RoundPage";

vi.mock("../rounds", async (orig) => ({
  ...(await orig<typeof import("../rounds")>()),
  openChatStream: vi.fn(() => () => {}),
}));

// Monaco doesn't run in jsdom: a plain textarea stands in for the open file
vi.mock("../components/CodeEditor", () => ({
  CodeEditor: ({
    files,
    active,
    readOnly,
    onChange,
  }: {
    files: Files;
    active: string | null;
    readOnly: boolean;
    onChange: (path: string, text: string) => void;
  }) =>
    active ? (
      <textarea
        aria-label={`Editing ${active}`}
        value={files[active] ?? ""}
        readOnly={readOnly}
        onChange={(e) => onChange(active, e.target.value)}
      />
    ) : null,
}));

const FILES: Files = {
  "README.md": "# Ledger\n",
  "ledger/core.py": "X = 1\n",
  "tests/test_core.py": "def test(): pass\n",
};
const STARTED = "2026-12-21T10:00:00+00:00";

const FIX = "https://github.com/acme/ledger/pull/7";
const PARTS: Problem["stages"] = [
  { title: "Fix it", body: "Second refunds vanish.", question: "Why twice?", answer: "One key for both." },
  { title: "Split it", body: "Split refunds across payments.", question: null, answer: null },
];

const RESULT: Result = {
  agent: true,
  skills: ["tdd"],
  seconds: 1421,
  parts: [
    { title: "Fix it", tries: [false, true], seconds: 600 },
    { title: "Split it", tries: [true], seconds: 821 },
  ],
};

const SKILL = { id: "s1", name: "tdd", description: "Tests first.", source_url: "https://github.com/a/tdd" };

type Server = {
  unlocked: number;
  solvedAt: string | null;
  attempt: boolean;
  files?: Files;
  /** How many parts the round has. */
  parts: number;
  /** What gg-login answers on the visitor's computer; it isn't running without. */
  ggLogin?: object;
  /** A chat with the AI from before the page opened. */
  chat?: Chat;
  calls: { method: string; url: string; body?: unknown }[];
};

function round(s: Server): Round {
  const solved = s.solvedAt !== null;
  return {
    problem: {
      slug: "ledger",
      number: 1,
      title: "Ledger refunds",
      difficulty: "medium",
      language: "python",
      summary: "Refunds go missing.",
      statement: "A small payments ledger.",
      interview: { company: "Stripe", round: "Bug squash", minutes: 45 },
      source: {
        name: "Ledger",
        url: "https://github.com/acme/ledger",
        license: "MIT",
        ...(solved ? { fix: FIX } : {}),
      },
      stages: PARTS.slice(0, s.parts).map((p, i) => ({
        title: p.title,
        body: i < s.unlocked ? p.body : null,
        question: solved || i + 1 < s.unlocked ? p.question : null,
        answer: solved || i + 1 < s.unlocked ? p.answer : null,
      })),
      files: FILES,
    },
    attempt: s.attempt
      ? {
          files: s.files ?? FILES,
          unlocked: s.unlocked,
          started_at: STARTED,
          updated_at: STARTED,
          solved_at: s.solvedAt,
          agent_busy: false,
        }
      : null,
    chats: s.chat
      ? [{ id: s.chat.id, status: s.chat.status, harness: "claude-code", model: s.chat.model }]
      : [],
    last_run: null,
    fastest: [{ name: "Ada", seconds: 1421, agent: true, skills: ["tdd"] }],
    skills: [SKILL],
  };
}

const test = (over: Partial<TestResult>): TestResult => ({
  name: "test_refund",
  file: "tests/test_core.py",
  stage: 0,
  status: "pass",
  message: "",
  details: "",
  duration_ms: 3,
  ...over,
});

function run(over: Partial<Run>): Run {
  return {
    id: "run-1",
    kind: "submit",
    status: "done",
    passed: true,
    stages_graded: 1,
    stages_total: 2,
    tests: [test({}), test({ name: "test_second_refund", file: "_grader/stage1/test_s1.py", stage: 1 })],
    stages: [
      { stage: 0, title: "Existing tests", passed: 1, total: 1 },
      { stage: 1, title: "Fix it", passed: 1, total: 1 },
    ],
    error: null,
    duration_ms: 1200,
    output: "2 passed",
    assist: {},
    created_at: STARTED,
    finished_at: STARTED,
    ...over,
  };
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function serve(s: Server, result: (s: Server) => Run) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      s.calls.push({ method, url, body });
      if (url === "/api/options")
        return json({
          harnesses: [
            { id: "claude-code", label: "Claude Code" },
            { id: "codex", label: "Codex" },
          ],
        });
      if (url === "http://127.0.0.1:5180/health") {
        if (!s.ggLogin) throw new TypeError("Failed to fetch");
        return json({ ok: true, name: "gg-login", version: "0.2.0", ...s.ggLogin });
      }
      if (s.chat && url === `/api/rounds/chats/${s.chat.id}`) return json(s.chat);
      if (url === "/api/rounds/ledger" && method === "GET") return json(round(s));
      if (url === "/api/rounds/ledger/files" && method === "PUT") {
        s.attempt = true;
        return json({
          unlocked: s.unlocked,
          started_at: STARTED,
          updated_at: STARTED,
          solved_at: null,
          agent_busy: false,
        });
      }
      if (url === "/api/rounds/ledger/runs" && method === "POST") {
        s.attempt = true;
        return json(run({ status: "queued", passed: null, kind: body.kind, tests: [], stages: [] }), 201);
      }
      if (url === "/api/rounds/ledger/agent" && method === "POST") {
        s.attempt = true;
        return json({ chat_id: "chat-1", turn: 1 }, 201);
      }
      if (url === "/api/rounds/ledger/result") return json(RESULT);
      if (url === "/api/rounds/ledger/submissions")
        return json({ submissions: s.calls.some((c) => c.url.endsWith("/runs")) ? [run({})] : [] });
      if (url.startsWith("/api/rounds/runs/")) {
        const done = result(s);
        if (done.passed && done.kind === "submit") {
          s.unlocked = Math.max(s.unlocked, Math.min(done.stages_graded + 1, s.parts));
          if (done.stages_graded >= s.parts) s.solvedAt = "2026-12-21T10:23:41+00:00";
        }
        return json(done);
      }
      return json({ error: "not_found" }, 404);
    }),
  );
}

function renderPage(me: Me | null) {
  render(
    <MemoryRouter initialEntries={["/rounds/ledger"]}>
      <Routes>
        <Route
          element={<Outlet context={{ me, meReady: true, refreshMe: () => {} } as unknown as ShellContext} />}
        >
          <Route path="rounds/:slug" element={<RoundPage />} />
          <Route path="rounds" element={<p>all rounds</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

const ada = { name: "Ada", consented: true } as Me;
const claude = {
  found: true,
  models: [
    { id: "opus", label: "Opus 5.6" },
    { id: "sonnet", label: "Sonnet 5.6" },
  ],
};
const codex = { found: true, models: [{ id: "gpt-6.2-sol", label: "GPT-6.2-Sol" }] };
const both = { allowed: true, clis: { claude, codex } };
const fresh = (): Server => ({
  unlocked: 1,
  solvedAt: null,
  attempt: false,
  parts: 2,
  ggLogin: both,
  calls: [],
});
const openAI = async () => {
  await screen.findByLabelText("Editing README.md");
  await userEvent.click(screen.getByRole("tab", { name: "AI" }));
};
const press = (name: RegExp) => userEvent.click(screen.getByRole("button", { name }));
const tests = () => within(screen.getByRole("region", { name: "Tests" }));

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

it("shows the question with its later parts locked, and opens the README", async () => {
  serve(fresh(), () => run({}));
  renderPage(null);
  expect(await screen.findByRole("heading", { level: 1, name: "Ledger refunds" })).toBeInTheDocument();
  expect(screen.getByText("Python, medium, 45 minutes")).toBeInTheDocument();
  expect(await screen.findByText("Second refunds vanish.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Part 2: Split it, locked" })).toBeDisabled();
  expect(screen.queryByText("Split refunds across payments.")).not.toBeInTheDocument();
  expect(await screen.findByLabelText("Editing README.md")).toHaveValue("# Ledger\n");
  expect(screen.getByText("45:00 left")).toBeInTheDocument();
  // nothing submitted yet, so there's nothing to show there
  expect(screen.queryByRole("tab", { name: "Submissions" })).not.toBeInTheDocument();
});

it("names no parts in a round with only one", async () => {
  serve({ ...fresh(), parts: 1 }, () => run({}));
  renderPage(null);
  expect(await screen.findByText("Second refunds vanish.")).toBeInTheDocument();
  expect(screen.queryByText(/Part 1/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "AI" }));
  expect(screen.getByRole("button", { name: "Write a failing test for this" })).toBeInTheDocument();
});

it("asks a visitor who isn't signed in to sign in before running, and keeps their edits in the browser", async () => {
  const s = fresh();
  serve(s, () => run({}));
  renderPage(null);
  await userEvent.click(await screen.findByRole("button", { name: "core.py" }));
  await userEvent.type(await screen.findByLabelText("Editing ledger/core.py"), "Y = 2");
  expect(await screen.findByText("Saved in this browser", {}, { timeout: 3000 })).toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem("rounds.files.ledger") ?? "{}")["ledger/core.py"]).toBe(
    "X = 1\nY = 2",
  );
  await press(/^Run/);
  expect(await screen.findByRole("dialog", { name: "Sign in" })).toBeInTheDocument();
  expect(s.calls.some((c) => c.url.endsWith("/runs"))).toBe(false);
});

it("saves a signed-in visitor's edits, and marks the files that changed", async () => {
  const s = fresh();
  serve(s, () => run({}));
  renderPage(ada);
  await userEvent.click(await screen.findByRole("button", { name: "core.py" }));
  await userEvent.type(await screen.findByLabelText("Editing ledger/core.py"), "!");
  await waitFor(() => expect(s.calls.some((c) => c.method === "PUT")).toBe(true), { timeout: 3000 });
  const put = s.calls.find((c) => c.method === "PUT") as { body: { files: Files } };
  expect(put.body.files["ledger/core.py"]).toBe("X = 1\n!");
  const files = within(screen.getByRole("navigation", { name: "Files" }));
  expect(files.getByRole("button", { name: "core.py, changed" })).toBeInTheDocument();
  expect(files.getByRole("button", { name: "README.md" })).toBeInTheDocument();
});

it("submits the files, says the part passed, and opens the next one", async () => {
  const s = fresh();
  serve(s, () => run({}));
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  await press(/^Submit/);
  expect(await tests().findByText("Part 1 passed. Part 2 is open")).toBeInTheDocument();
  expect(s.calls.find((c) => c.url === "/api/rounds/ledger/runs")?.body).toEqual({
    kind: "submit",
    files: FILES,
  });
  expect(tests().getByText("Second refund")).toBeInTheDocument();
  await press(/^Go to Part 2/);
  expect(await screen.findByText("Split refunds across payments.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "Submissions" }));
  expect(screen.getByRole("button", { name: /^Passed/ })).toBeInTheDocument();
  expect(screen.getByText("with tdd")).toBeInTheDocument();
});

it("shows what a hidden test wanted and what it got", async () => {
  serve(fresh(), () =>
    run({
      passed: false,
      tests: [
        test({}),
        test({
          name: "test_second_refund",
          file: "_grader/stage1/test_s1.py",
          stage: 1,
          status: "fail",
          message: "Failed: Expected: 1000\nGot: 1500",
        }),
      ],
    }),
  );
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  await press(/^Submit/);
  expect(await tests().findByText("1 of 1 hidden tests failed")).toBeInTheDocument();
  expect(tests().getByText("1000")).toBeInTheDocument();
  expect(tests().getByText("1500")).toBeInTheDocument();
});

it("shows a failing test's message, with the traceback on request", async () => {
  serve(fresh(), () =>
    run({
      kind: "run",
      passed: false,
      tests: [test({ status: "fail", message: "assert 1 == 2", details: "line 9 of core.py" })],
      stages: [{ stage: 0, title: "Existing tests", passed: 0, total: 1 }],
    }),
  );
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  await press(/^Run/);
  expect(await tests().findByText("1 failed, 0 passed")).toBeInTheDocument();
  expect(tests().getByText("assert 1 == 2")).toBeInTheDocument();
  await press(/^Show the traceback/);
  expect(tests().getByText("line 9 of core.py")).toBeInTheDocument();
});

it("tells how a solved round went, and shares it without giving anything away", async () => {
  serve({ ...fresh(), unlocked: 2, attempt: true }, () => run({ stages_graded: 2 }));
  const user = userEvent.setup();
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  expect(screen.queryByRole("link", { name: "See how Ledger fixed it" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /^Submit/ }));
  const card = within(await screen.findByRole("dialog", { name: "Solved" }));
  expect(card.getByText("23:41")).toBeInTheDocument();
  expect(card.getByRole("link", { name: "More rounds" })).toHaveAttribute("href", "/rounds");
  expect(await card.findByText("with tdd")).toBeInTheDocument();
  expect(card.getByRole("link", { name: "See how Ledger fixed it" })).toHaveAttribute("href", FIX);

  await user.click(card.getByRole("button", { name: "Copy result to share" }));
  expect(await navigator.clipboard.readText()).toBe(
    [
      "GG Skills: Ledger refunds, a bug in Ledger",
      "Solved in 23:41 with tdd",
      "🟥🟩 🟩",
      "http://localhost:3000/rounds/ledger",
    ].join("\n"),
  );
});

it("sends the AI the files and the skill, streams its reply, and shows what it changed", async () => {
  const emit: { current: { event: (e: ChatEvent) => void; status: (s: ChatStatus) => void } | null } = {
    current: null,
  };
  vi.mocked(rounds.openChatStream).mockImplementation((_id, onEvent, onStatus) => {
    emit.current = { event: onEvent, status: onStatus };
    return () => {};
  });
  const s = fresh();
  serve(s, () => run({}));
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  await userEvent.click(screen.getByRole("tab", { name: "AI" }));
  // the models are the ones this computer's CLIs list, starting on the first one's default
  const model = await screen.findByRole("combobox", { name: "Model" });
  expect(model).toHaveValue("claude-code|opus");
  expect(
    within(model)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual(["Opus 5.6", "Sonnet 5.6", "GPT-6.2-Sol"]);
  await userEvent.selectOptions(model, "Sonnet 5.6");
  expect(await screen.findByRole("button", { name: "Walk me through this codebase" })).toBeInTheDocument();
  // the skill picked for this part comes with its source
  expect(screen.getByRole("link", { name: /source/i })).toHaveAttribute("href", SKILL.source_url);
  await userEvent.type(screen.getByRole("textbox", { name: "Ask the AI" }), "Fix the refund bug{Enter}");

  await waitFor(() => expect(emit.current).not.toBeNull());
  expect(s.calls.find((x) => x.url === "/api/rounds/ledger/agent")?.body).toEqual({
    text: "Fix the refund bug",
    harness: "claude-code",
    model: { id: "sonnet", label: "Sonnet 5.6" },
    skill_id: "s1",
    files: FILES,
  });
  // the browser takes the turn, to run it on this computer
  await waitFor(() => expect(s.calls.some((x) => x.url === "/api/rounds/chats/chat-1/claim")).toBe(true));
  expect(await screen.findByText("Read-only while the AI works")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByTitle("Starts at your first change")).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: /^Run/ })).toBeDisabled();

  s.files = { ...FILES, "ledger/core.py": "X = 2\n" };
  emit.current?.event({ id: 1, turn: 1, kind: "text", payload: { text: "Fixed the key." } });
  emit.current?.status("ready");

  expect(await screen.findByText("Changed 1 file")).toBeInTheDocument();
  expect(screen.getByText("Fixed the key.")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: /^Run/ })).toBeEnabled());

  await userEvent.click(screen.getByRole("button", { name: /^ledger\/core\.py/ }));
  expect(await screen.findByText("What the AI changed in ledger / core.py")).toBeInTheDocument();
  await press(/^Undo this change/);
  await press(/^core\.py/);
  expect(await screen.findByLabelText("Editing ledger/core.py")).toHaveValue("X = 1\n");
});

it("shows how to connect until gg-login has the visitor's CLI, and only then sends", async () => {
  const s: Server = { ...fresh(), ggLogin: undefined };
  serve(s, () => run({}));
  renderPage(ada);
  await openAI();
  const connect = within(await screen.findByRole("region", { name: "Connect your Claude Code or Codex" }));
  expect(connect.getByRole("status")).toHaveTextContent("Waiting for gg-login");
  expect(connect.getByText(/^gg-login@[\d.]+$/)).toBeInTheDocument();
  await userEvent.type(screen.getByRole("textbox", { name: "Ask the AI" }), "Hello{Enter}");
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  expect(s.calls.some((c) => c.url.endsWith("/agent"))).toBe(false);

  // no model to pick while nothing is connected
  expect(screen.getByText("No AI connected")).toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "Model" })).not.toBeInTheDocument();

  await userEvent.click(connect.getByRole("button", { name: "Codex" }));
  expect(connect.getByRole("heading", { name: /^Install Codex/ })).toBeInTheDocument();

  // Codex was being set up and gg-login has only Claude Code: the setup stays, and Claude Code can be used
  s.ggLogin = { allowed: true, clis: { claude, codex: { found: false } } };
  expect(await screen.findByText("Claude Code connected", {}, { timeout: 4000 })).toBeInTheDocument();
  expect(screen.getByText("gg-login can't find Codex")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();

  s.ggLogin = both;
  expect(
    await screen.findByText("Claude Code and Codex connected", {}, { timeout: 4000 }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: /^Connect/ })).not.toBeInTheDocument();
}, 12_000);

it("offers only the models of the CLIs that are connected", async () => {
  localStorage.setItem("rounds.agent", JSON.stringify({ harness: "claude-code", model: "sonnet" }));
  const s: Server = {
    ...fresh(),
    ggLogin: { allowed: true, clis: { claude: { found: false }, codex } },
  };
  serve(s, () => run({}));
  renderPage(ada);
  await openAI();
  expect(await screen.findByText("Codex connected")).toBeInTheDocument();
  const model = screen.getByRole("combobox", { name: "Model" });
  expect(model).toHaveValue("codex|gpt-6.2-sol");
  expect(within(model).queryByRole("option", { name: "Sonnet 5.6" })).not.toBeInTheDocument();

  // the other one's setup opens and closes from the status
  await userEvent.click(screen.getByRole("button", { name: "Connect Claude Code" }));
  const setup = within(screen.getByRole("region", { name: "Connect your Claude Code" }));
  expect(setup.getByRole("heading", { name: /^Install Claude Code/ })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("region", { name: /^Connect/ })).not.toBeInTheDocument();

  // once it's there, the model picked before comes back
  s.ggLogin = both;
  expect(
    await screen.findByText("Claude Code and Codex connected", {}, { timeout: 4000 }),
  ).toBeInTheDocument();
  expect(model).toHaveValue("claude-code|sonnet");
}, 10_000);

it("asks for an update when a CLI is there but doesn't list its models", async () => {
  serve({ ...fresh(), ggLogin: { allowed: true, clis: { claude: { found: true }, codex } } }, () => run({}));
  renderPage(ada);
  await openAI();
  await userEvent.click(await screen.findByRole("button", { name: "Connect Claude Code" }));
  expect(screen.getByText("Claude Code didn't list its models. Update it and gg-login.")).toBeInTheDocument();
});

it("shows what the CLI said when a turn failed", async () => {
  const chat: Chat = {
    id: "chat-0",
    status: "void",
    agent: "Claude Code",
    model: "Sonnet 5.5",
    skill: "tdd",
    turn: 1,
    messages: [{ turn: 1, text: "Find the bug" }],
    events: [{ id: 1, turn: 1, kind: "error", payload: { message: "You've hit your session limit." } }],
    failure_reason: "local_failed",
  };
  serve({ ...fresh(), attempt: true, chat }, () => run({}));
  renderPage(ada);
  await openAI();
  expect(await screen.findByText("Claude Code · Sonnet 5.5 · tdd")).toBeInTheDocument();
  expect(screen.getByText("Find the bug")).toBeInTheDocument();
  expect(screen.getByText("You've hit your session limit.")).toBeInTheDocument();
});

it("works without a skill once the visitor takes it off, and remembers that", async () => {
  serve(fresh(), () => run({}));
  renderPage(ada);
  await screen.findByLabelText("Editing README.md");
  await userEvent.click(screen.getByRole("tab", { name: "AI" }));
  await press(/^Skill: tdd/);
  await press(/^No skill/);
  expect(screen.getByRole("button", { name: /^Skill: none/ })).toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem("rounds.skill.ledger") ?? "")).toEqual({ skill: null });
});

it("has a theme of its own, dark until it's switched", async () => {
  serve(fresh(), () => run({}));
  renderPage(null);
  await screen.findByLabelText("Editing README.md");
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  await press(/^Switch to light/);
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
  expect(localStorage.getItem("gg-theme")).toBeNull();
});

it("starts over from the first files", async () => {
  const s: Server = { ...fresh(), files: { ...FILES, "ledger/core.py": "X = 9\n" }, attempt: true };
  serve(s, () => run({}));
  renderPage(null);
  await userEvent.click(await screen.findByRole("button", { name: /^core\.py/ }));
  expect(await screen.findByLabelText("Editing ledger/core.py")).toHaveValue("X = 9\n");
  await press(/^Start over/);
  const ask = within(screen.getByRole("alertdialog", { name: "Start over?" }));
  await userEvent.click(ask.getByRole("button", { name: "Start over" }));
  await press(/^core\.py/);
  expect(await screen.findByLabelText("Editing ledger/core.py")).toHaveValue("X = 1\n");
});
