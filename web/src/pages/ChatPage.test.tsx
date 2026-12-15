import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { Chat, ChatEvent, ChatFiles, StreamStatus } from "../api";
import * as api from "../api";
import { ChatPage } from "./ChatPage";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  getChat: vi.fn(),
  voteChat: vi.fn(),
  createChat: vi.fn(),
  openChatStream: vi.fn(),
  giveConsent: vi.fn(),
  signIn: vi.fn(),
  sendFollowUp: vi.fn(),
}));

const ev = (id: number, side: "a" | "b", kind: string, payload: Record<string, unknown>): ChatEvent => ({
  id,
  side,
  turn: 1,
  kind,
  payload,
});

const chat = (over: Partial<Chat> = {}): Chat => ({
  id: "b1",
  status: "ready",
  queue_position: 0,
  skill: { id: "s1", name: "frontend-design", repo: "org/fd", source_url: "https://github.com/org/fd" },
  harness: "claude-code",
  harness_label: "Claude Code",
  model: "Sonnet 5.5",
  billing: "corridor",
  mode: "test",
  task: "Build a landing page",
  turn: 1,
  max_turns: 3,
  is_owner: true,
  can_vote: (over.status ?? "ready") === "ready",
  can_follow_up: (over.status ?? "ready") === "ready",
  events: [
    ev(1, "a", "text", { text: "Alpha answer" }),
    ev(2, "b", "text", { text: "Beta answer" }),
    ev(3, "a", "done", {}),
    ev(4, "b", "done", {}),
  ],
  files: { a: ["index.html"], b: [] },
  failure_side: null,
  failure_reason: null,
  vote: null,
  reveal: null,
  ...over,
});

let emit: {
  event: (e: ChatEvent) => void;
  status: (s: StreamStatus) => void;
  error: () => void;
  files: (f: ChatFiles) => void;
};
const close = vi.fn();

beforeEach(() => {
  vi.mocked(api.openChatStream).mockImplementation((_id, onEvent, onStatus, onError, onFiles) => {
    emit = { event: onEvent, status: onStatus, error: () => onError?.(), files: (f) => onFiles?.(f) };
    return close;
  });
});
afterEach(() => vi.resetAllMocks());

const waitForStream = () => waitFor(() => expect(api.openChatStream).toHaveBeenCalled());

function renderPage() {
  const ctx = { me: { login: "ann", consented: true }, refreshMe: vi.fn(), refreshChats: vi.fn() };
  render(
    <MemoryRouter initialEntries={["/c/b1"]}>
      <Routes>
        <Route element={<Outlet context={ctx} />}>
          <Route path="c/:id" element={<ChatPage />} />
          <Route path="/" element={<p>start page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  return ctx;
}

test("shows vote row when can_vote", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat());
  renderPage();
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
  expect(screen.getByText("Claude Code · Sonnet 5.5")).toBeInTheDocument();
  expect(screen.getByText("frontend-design")).toBeInTheDocument();
  expect(screen.getByText("Build a landing page")).toBeInTheDocument();
  expect(screen.getByPlaceholderText("Ask both a follow-up…")).toBeEnabled();
  expect(screen.queryByText(/with frontend-design/)).not.toBeInTheDocument();
});

test("after voting shows tags and outcome and hides vote row and follow-up box", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat());
  vi.mocked(api.voteChat).mockResolvedValue(
    chat({
      status: "voted",
      can_vote: false,
      can_follow_up: false,
      vote: "a",
      events: [
        ev(1, "a", "skill_loaded", { skill: "frontend-design" }),
        ev(2, "a", "text", { text: "Alpha answer" }),
        ev(3, "b", "text", { text: "Beta answer" }),
      ],
      reveal: { skill_side: "a", skill_loaded: true, outcome: "The skill won this one." },
    }),
  );
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "A is better" }));
  expect(await screen.findByText("with frontend-design")).toBeInTheDocument();
  expect(screen.getByText("no skill")).toBeInTheDocument();
  expect(screen.getByText("The skill won this one.")).toBeInTheDocument();
  expect(screen.getByText(/Answer A had frontend-design, answer B had no skill\./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "New chat" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Leaderboard" })).toBeInTheDocument();
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
  expect(screen.queryByPlaceholderText("Ask both a follow-up…")).not.toBeInTheDocument();
});

test("queued shows queue position", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    chat({ status: "queued", queue_position: 2, can_vote: false, events: [], files: { a: [], b: [] } }),
  );
  renderPage();
  expect(await screen.findByText("Waiting for a free sandbox · 2 ahead of you")).toBeInTheDocument();
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
});

test("streamed events are deduped by id", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    chat({
      status: "running",
      can_vote: false,
      events: [ev(1, "a", "text", { text: "Alpha answer" })],
      files: { a: [], b: [] },
    }),
  );
  renderPage();
  await screen.findByText("Alpha answer");
  await waitForStream();
  act(() => {
    emit.event(ev(1, "a", "text", { text: "Alpha answer" }));
    emit.event(ev(2, "b", "text", { text: "Beta answer" }));
    emit.event(ev(2, "b", "text", { text: "Beta answer" }));
  });
  expect(screen.getAllByText("Alpha answer")).toHaveLength(1);
  expect(screen.getAllByText("Beta answer")).toHaveLength(1);
});

test("a ready status refetches so voting opens", async () => {
  vi.mocked(api.getChat)
    .mockResolvedValueOnce(chat({ status: "running", can_vote: false }))
    .mockResolvedValueOnce(chat());
  renderPage();
  await screen.findByText("Alpha answer");
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
  await waitForStream();
  act(() => emit.status({ status: "ready", queue_position: 0 }));
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
});

test("a final status from the stream refetches the chat for the reveal", async () => {
  vi.mocked(api.getChat)
    .mockResolvedValueOnce(chat())
    .mockResolvedValueOnce(
      chat({
        status: "voted",
        can_vote: false,
        vote: "tie",
        reveal: { skill_side: "b", skill_loaded: true, outcome: null },
        events: [ev(1, "a", "text", { text: "Renumbered" })],
      }),
    );
  renderPage();
  await screen.findByText("Which is better?");
  await waitForStream();
  act(() => emit.status({ status: "voted", queue_position: 0 }));
  expect(await screen.findByText("Renumbered")).toBeInTheDocument();
  expect(screen.queryByText("Alpha answer")).not.toBeInTheDocument();
  expect(screen.getByText(/Answer B had frontend-design, answer A had no skill\./)).toBeInTheDocument();
});

test("a dropped connection shows a quiet notice until events resume", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat({ status: "running", can_vote: false }));
  renderPage();
  await screen.findByText("Alpha answer");
  await waitForStream();
  act(() => emit.error());
  expect(screen.getByText("Connection lost. Reconnecting…")).toBeInTheDocument();
  act(() => emit.event(ev(5, "a", "text", { text: "More" })));
  expect(screen.queryByText("Connection lost. Reconnecting…")).not.toBeInTheDocument();
});

test("auto chats explain which answer didn't finish", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    chat({
      status: "auto",
      can_vote: false,
      failure_side: "b",
      failure_reason: "timed out",
      reveal: { skill_side: "a", skill_loaded: true, outcome: "The skill won." },
    }),
  );
  renderPage();
  expect(
    await screen.findByText("Answer B didn't finish (timed out), so this chat was scored automatically."),
  ).toBeInTheDocument();
});

test("a void chat can be run again with the same settings", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat({ status: "void", can_vote: false }));
  vi.mocked(api.createChat).mockResolvedValue({ id: "b2" });
  const ctx = renderPage();
  expect(
    await screen.findByText("Something went wrong on our side. This chat doesn't count."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Run it again" }));
  await waitFor(() =>
    expect(api.createChat).toHaveBeenCalledWith({
      skill_id: "s1",
      harness: "claude-code",
      model: "Sonnet 5.5",
      task: "Build a landing page",
      mode: "test",
    }),
  );
  await waitFor(() => expect(ctx.refreshChats).toHaveBeenCalled());
});

const used = (over: Partial<Chat> = {}) =>
  chat({
    mode: "use",
    can_vote: false,
    events: [
      ev(1, "a", "skill_loaded", { skill: "frontend-design" }),
      ev(2, "a", "text", { text: "Here is your page." }),
      ev(3, "a", "done", {}),
    ],
    files: { a: ["index.html"], b: [] },
    ...over,
  });

test("a chat that just uses the skill shows one answer with the skill and no vote", async () => {
  vi.mocked(api.getChat).mockResolvedValue(used());
  renderPage();
  expect(await screen.findByText("Here is your page.")).toBeInTheDocument();
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Answer"]);
  expect(screen.getByText("with frontend-design")).toBeInTheDocument();
  expect(screen.getByText("Just use")).toBeInTheDocument();
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
  expect(screen.getByPlaceholderText("Ask a follow-up…")).toBeEnabled();
  expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
  expect(screen.getByText(/You can keep asking/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "index.html" }));
  expect(screen.getByRole("complementary", { name: "File index.html" })).toHaveTextContent(/^Answer(?! A)/);
});

test("a blind test says so in its head", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat());
  renderPage();
  expect(await screen.findByText("Blind test")).toBeInTheDocument();
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
    "Answer A",
    "Answer B",
  ]);
});

test("a use chat that failed runs again as a use chat, and says what went wrong", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    used({ status: "void", can_follow_up: false, failure_side: "a", failure_reason: "timeout" }),
  );
  vi.mocked(api.createChat).mockResolvedValue({ id: "b3" });
  renderPage();
  expect(await screen.findByText("The answer didn't finish (timeout).")).toBeInTheDocument();
  expect(screen.queryByText(/doesn't count/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Run it again" }));
  await waitFor(() =>
    expect(api.createChat).toHaveBeenCalledWith(
      expect.objectContaining({ mode: "use", task: "Build a landing page" }),
    ),
  );
});

test("a 409 on vote refetches the chat", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat());
  vi.mocked(api.voteChat).mockRejectedValue(new api.ApiError(409, { error: "conflict" }));
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "Tie" }));
  await waitFor(() => expect(api.getChat).toHaveBeenCalledTimes(2));
});

test("the follow-up box shows only when the chat can take one", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat({ can_follow_up: false }));
  renderPage();
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
  expect(screen.queryByPlaceholderText("Ask both a follow-up…")).not.toBeInTheDocument();
});

test("a sent follow-up refetches and both answers show they're working on the new turn", async () => {
  vi.mocked(api.getChat)
    .mockResolvedValueOnce(chat())
    .mockResolvedValue(chat({ status: "running", turn: 2, can_vote: false, can_follow_up: false }));
  vi.mocked(api.sendFollowUp).mockResolvedValue({ turn: 2 });
  renderPage();
  await userEvent.type(await screen.findByPlaceholderText("Ask both a follow-up…"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  expect(api.sendFollowUp).toHaveBeenCalledWith("b1", "Add a footer");
  // turn 1's "done" events don't count for turn 2
  await waitFor(() => expect(screen.getAllByText("Thinking", { selector: ".sr-only" })).toHaveLength(2));
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
});

test("a follow-up shows at once, above the answers written for it", async () => {
  const turn2 = (e: ChatEvent): ChatEvent => ({ ...e, turn: 2 });
  vi.mocked(api.getChat)
    .mockResolvedValueOnce(chat())
    .mockResolvedValue(
      chat({
        status: "running",
        turn: 2,
        can_vote: false,
        can_follow_up: false,
        messages: [{ turn: 2, text: "No, I want a PDF" }],
        events: [...chat().events, turn2(ev(5, "a", "text", { text: "Making the PDF" }))],
      }),
    );
  let accept: (v: { turn: number }) => void = () => {};
  vi.mocked(api.sendFollowUp).mockReturnValue(new Promise((resolve) => (accept = resolve)));
  renderPage();
  await userEvent.type(await screen.findByPlaceholderText("Ask both a follow-up…"), "No, I want a PDF");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await act(async () => accept({ turn: 2 }));
  // the message is on the page before the refetched chat arrives, and stays once it has
  const bubble = await screen.findByText("No, I want a PDF", { selector: ".task-bubble" });
  expect(await screen.findByText("Making the PDF")).toBeInTheDocument();
  const followUp = screen.getByRole("region", { name: "Follow-up 1" });
  expect(followUp).toContainElement(bubble);
  expect(followUp).toHaveTextContent("Making the PDF");
  expect(screen.getByRole("region", { name: "Task" })).toHaveTextContent("Alpha answer");
  expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
});

test("a side's files show as soon as the stream sends them, while the other side still works", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    chat({
      status: "running",
      can_vote: false,
      can_follow_up: false,
      events: [ev(1, "a", "text", { text: "Alpha answer" }), ev(2, "a", "done", {})],
      files: { a: [], b: [] },
    }),
  );
  renderPage();
  await waitForStream();
  expect(screen.queryByRole("button", { name: "deck.pptx" })).not.toBeInTheDocument();
  act(() => emit.files({ a: ["deck.pptx"], b: [] }));
  expect(await screen.findByRole("button", { name: "deck.pptx" })).toBeInTheDocument();
  expect(screen.getAllByText("Thinking", { selector: ".sr-only" })).toHaveLength(1);
});

test("with a file open, the chat beside it shows only the answer it belongs to", async () => {
  vi.mocked(api.getChat).mockResolvedValue(chat());
  renderPage();
  expect(await screen.findByRole("heading", { name: "Answer B" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "index.html" }));
  expect(screen.getByRole("complementary", { name: "File index.html" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Answer A" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Answer B" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Close preview" }));
  expect(screen.getByRole("heading", { name: "Answer B" })).toBeInTheDocument();
});

test("a plan-limited chat links to ChatGPT usage", async () => {
  vi.mocked(api.getChat).mockResolvedValue(
    chat({
      status: "void",
      can_vote: false,
      can_follow_up: false,
      billing: "chatgpt",
      failure_reason: "plan_limit",
    }),
  );
  renderPage();
  expect(await screen.findByText("Usage limit reached")).toBeInTheDocument();
  expect(screen.getByText(/your ChatGPT plan$/, { exact: false })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Manage usage" })).toHaveAttribute(
    "href",
    "https://chatgpt.com/settings/usage",
  );
});

test("offers a retry if the final snapshot could not be loaded", async () => {
  vi.mocked(api.getChat)
    .mockResolvedValueOnce(chat({ status: "running", can_vote: false, can_follow_up: false }))
    .mockRejectedValueOnce(new Error("network"))
    .mockResolvedValueOnce(
      chat({
        status: "voted",
        can_vote: false,
        can_follow_up: false,
        reveal: { skill_side: "a", skill_loaded: true, outcome: "That counts as a win." },
      }),
    );
  renderPage();
  await screen.findByText("Answer A");
  await waitForStream();
  act(() => emit.status({ status: "voted", queue_position: 0 }));
  const retry = await screen.findByRole("button", { name: "Retry loading chat" });
  await userEvent.click(retry);
  expect(await screen.findByText(/Answer A had frontend-design/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Retry loading chat" })).toBeNull();
});
