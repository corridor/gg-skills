import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { Battle, BattleEvent, StreamStatus } from "../api";
import * as api from "../api";
import { BattlePage } from "./BattlePage";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  getBattle: vi.fn(),
  voteBattle: vi.fn(),
  createBattle: vi.fn(),
  openBattleStream: vi.fn(),
  giveConsent: vi.fn(),
  signIn: vi.fn(),
  sendFollowUp: vi.fn(),
}));

const ev = (id: number, side: "a" | "b", kind: string, payload: Record<string, unknown>): BattleEvent => ({
  id,
  side,
  turn: 1,
  kind,
  payload,
});

const battle = (over: Partial<Battle> = {}): Battle => ({
  id: "b1",
  status: "ready",
  queue_position: 0,
  skill: { id: "s1", name: "frontend-design", repo: "org/fd", source_url: "https://github.com/org/fd" },
  harness: "claude-code",
  harness_label: "Claude Code",
  model: "Sonnet 5.5",
  billing: "corridor",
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

let emit: { event: (e: BattleEvent) => void; status: (s: StreamStatus) => void; error: () => void };
const close = vi.fn();

beforeEach(() => {
  vi.mocked(api.openBattleStream).mockImplementation((_id, onEvent, onStatus, onError) => {
    emit = { event: onEvent, status: onStatus, error: () => onError?.() };
    return close;
  });
});
afterEach(() => vi.resetAllMocks());

const waitForStream = () => waitFor(() => expect(api.openBattleStream).toHaveBeenCalled());

function renderPage() {
  const ctx = { me: { login: "ann", consented: true }, refreshMe: vi.fn(), refreshBattles: vi.fn() };
  render(
    <MemoryRouter initialEntries={["/b/b1"]}>
      <Routes>
        <Route element={<Outlet context={ctx} />}>
          <Route path="b/:id" element={<BattlePage />} />
          <Route path="/" element={<p>start page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  return ctx;
}

test("shows vote row when can_vote", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(battle());
  renderPage();
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
  expect(screen.getByText("Claude Code · Sonnet 5.5")).toBeInTheDocument();
  expect(screen.getByText("frontend-design")).toBeInTheDocument();
  expect(screen.getByText("Build a landing page")).toBeInTheDocument();
  expect(screen.getByPlaceholderText("Ask both a follow-up…")).toBeEnabled();
  expect(screen.queryByText(/with frontend-design/)).not.toBeInTheDocument();
});

test("after voting shows tags and outcome and hides vote row and follow-up box", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(battle());
  vi.mocked(api.voteBattle).mockResolvedValue(
    battle({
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
  expect(screen.getByRole("link", { name: "New battle" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Leaderboard" })).toBeInTheDocument();
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
  expect(screen.queryByPlaceholderText("Ask both a follow-up…")).not.toBeInTheDocument();
});

test("queued shows queue position", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(
    battle({ status: "queued", queue_position: 2, can_vote: false, events: [], files: { a: [], b: [] } }),
  );
  renderPage();
  expect(await screen.findByText("Waiting for a free sandbox · 2 ahead of you")).toBeInTheDocument();
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
});

test("streamed events are deduped by id", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(
    battle({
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
  vi.mocked(api.getBattle)
    .mockResolvedValueOnce(battle({ status: "running", can_vote: false }))
    .mockResolvedValueOnce(battle());
  renderPage();
  await screen.findByText("Alpha answer");
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
  await waitForStream();
  act(() => emit.status({ status: "ready", queue_position: 0 }));
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
});

test("a final status from the stream refetches the battle for the reveal", async () => {
  vi.mocked(api.getBattle)
    .mockResolvedValueOnce(battle())
    .mockResolvedValueOnce(
      battle({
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
  vi.mocked(api.getBattle).mockResolvedValue(battle({ status: "running", can_vote: false }));
  renderPage();
  await screen.findByText("Alpha answer");
  await waitForStream();
  act(() => emit.error());
  expect(screen.getByText("Connection lost. Reconnecting…")).toBeInTheDocument();
  act(() => emit.event(ev(5, "a", "text", { text: "More" })));
  expect(screen.queryByText("Connection lost. Reconnecting…")).not.toBeInTheDocument();
});

test("auto battles explain which answer didn't finish", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(
    battle({
      status: "auto",
      can_vote: false,
      failure_side: "b",
      failure_reason: "timed out",
      reveal: { skill_side: "a", skill_loaded: true, outcome: "The skill won." },
    }),
  );
  renderPage();
  expect(
    await screen.findByText("Answer B didn't finish (timed out), so this battle was scored automatically."),
  ).toBeInTheDocument();
});

test("a void battle can be run again with the same settings", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(battle({ status: "void", can_vote: false }));
  vi.mocked(api.createBattle).mockResolvedValue({ id: "b2" });
  const ctx = renderPage();
  expect(
    await screen.findByText("Something went wrong on our side. This battle doesn't count."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Run it again" }));
  await waitFor(() =>
    expect(api.createBattle).toHaveBeenCalledWith({
      skill_id: "s1",
      harness: "claude-code",
      model: "Sonnet 5.5",
      task: "Build a landing page",
    }),
  );
  await waitFor(() => expect(ctx.refreshBattles).toHaveBeenCalled());
});

test("a 409 on vote refetches the battle", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(battle());
  vi.mocked(api.voteBattle).mockRejectedValue(new api.ApiError(409, { error: "conflict" }));
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "Tie" }));
  await waitFor(() => expect(api.getBattle).toHaveBeenCalledTimes(2));
});

test("the follow-up box shows only when the battle can take one", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(battle({ can_follow_up: false }));
  renderPage();
  expect(await screen.findByText("Which is better?")).toBeInTheDocument();
  expect(screen.queryByPlaceholderText("Ask both a follow-up…")).not.toBeInTheDocument();
});

test("a sent follow-up refetches and both answers show they're working on the new turn", async () => {
  vi.mocked(api.getBattle)
    .mockResolvedValueOnce(battle())
    .mockResolvedValue(battle({ status: "running", turn: 2, can_vote: false, can_follow_up: false }));
  vi.mocked(api.sendFollowUp).mockResolvedValue({ turn: 2 });
  renderPage();
  await userEvent.type(await screen.findByPlaceholderText("Ask both a follow-up…"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  expect(api.sendFollowUp).toHaveBeenCalledWith("b1", "Add a footer");
  // turn 1's "done" events don't count for turn 2
  await waitFor(() => expect(screen.getAllByText("Working…")).toHaveLength(2));
  expect(screen.queryByText("Which is better?")).not.toBeInTheDocument();
});

test("a plan-limited battle links to ChatGPT usage", async () => {
  vi.mocked(api.getBattle).mockResolvedValue(
    battle({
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
  vi.mocked(api.getBattle)
    .mockResolvedValueOnce(battle({ status: "running", can_vote: false, can_follow_up: false }))
    .mockRejectedValueOnce(new Error("network"))
    .mockResolvedValueOnce(
      battle({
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
  const retry = await screen.findByRole("button", { name: "Retry loading battle" });
  await userEvent.click(retry);
  expect(await screen.findByText(/Answer A had frontend-design/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Retry loading battle" })).toBeNull();
});
