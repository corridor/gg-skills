import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { Game, GameAnswer, GameBoard, GamePlay, Me } from "../api";
import { keepDraft, markSigningIn } from "../draft";
import { GameLeaderboardPage } from "./GameLeaderboardPage";
import { HomePage } from "./GamePage";

const me = { login: "octocat" } as Me;
const texts = ["one", "two", "three", "four", "robot"];
const hidden: GameAnswer[] = texts.map((text) => ({ text, by: null }));
const open: GameAnswer[] = texts.map((text) =>
  text === "robot"
    ? { text, by: "ai" }
    : {
        text,
        by: "person",
        credit: {
          author: `author ${text}`,
          year: 2010,
          url: `https://source.test/${text}`,
          license: "CC BY-SA 2.5",
          license_url: "https://license.test/",
        },
      },
);
const playing: GamePlay = {
  question: "Tabs or spaces?",
  year: 2010,
  answers: hidden,
  tries: 0,
  max_tries: 3,
  elapsed_ms: 5000,
  done: false,
  found: null,
  stars: null,
  reveal: null,
};
const won: GamePlay = {
  ...playing,
  answers: open,
  tries: 2,
  elapsed_ms: 41000,
  done: true,
  found: true,
  stars: 2,
  reveal: {
    with_skill: true,
    skill: { name: "humanizer", url: "https://skill.test/", does: "makes AI text sound human" },
    model: "Claude Sonnet 5.5",
    other_text: "robot alone",
    first_try_rate: 0.34,
  },
};
const CATEGORIES = ["Design", "Docs", "DevOps", "Testing", "Planning"];
const game = (plays: (GamePlay | null)[], more: Partial<Game> = {}): Game => ({
  number: 12,
  day: "2026-12-28",
  next_at: null,
  streak: 0,
  rounds: CATEGORIES.map((category, i) => ({ category, play: plays[i] ?? null })),
  result: null,
  ...more,
});
const finished = game([won, won, won, won, won], {
  streak: 3,
  result: { stars: 10, time_ms: 205000, rank: 4 },
});

type Reply = { status?: number; body: unknown };
function mockApi(replies: Record<string, Reply | Reply[]>) {
  const sent: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      sent.push({ url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      const reply = replies[url];
      const r = Array.isArray(reply) ? reply.shift() : reply;
      return new Response(JSON.stringify(r?.body ?? {}), { status: r ? (r.status ?? 200) : 500 });
    }),
  );
  return sent;
}

// browsers have begun to return a promise here
beforeEach(() =>
  vi.stubGlobal(
    "scrollTo",
    vi.fn(async () => {}),
  ),
);
afterEach(() => vi.unstubAllGlobals());

const renderAt = (path: string, user: Me | null = null) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<Outlet context={{ me: user, meReady: true } as ShellContext} />}>
          <Route index element={<HomePage />} />
          <Route path="test" element={<p>the composer</p>} />
          <Route path="leaderboard" element={<GameLeaderboardPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );

describe("the game", () => {
  it("starts a round's clock only when the player presses play", async () => {
    const sent = mockApi({
      "/api/game": { body: game([], { streak: 3 }) },
      "/api/game/start": { body: game([playing], { streak: 3 }) },
    });
    renderAt("/");
    expect(await screen.findByText(/3 days in a row/)).toBeInTheDocument();
    for (const category of CATEGORIES) expect(screen.getByText(category)).toBeInTheDocument();
    expect(sent.map((s) => s.url)).toEqual(["/api/game"]);
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(sent[1]).toEqual({ url: "/api/game/start", body: { number: 12, round: 1 } });
    expect(await screen.findByRole("heading", { name: "Tabs or spaces?" })).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent("0:05");
    expect(screen.getByRole("img", { name: "Round 1 of 5" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tap the one AI wrote" })).toBeDisabled();
  });

  it("picks up at the next round, with the earlier ones open to look at", async () => {
    mockApi({ "/api/game": { body: game([won, won]) } });
    renderAt("/");
    expect(await screen.findByRole("button", { name: "Play round 3" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "See round 1, Design" }));
    expect(screen.getByRole("heading", { name: "Nice catch" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to the rounds" }));
    expect(screen.getByRole("button", { name: "Play round 3" })).toBeInTheDocument();
  });

  it("guesses only after a second press, and turns a wrong answer over", async () => {
    const wrong = {
      ...playing,
      tries: 1,
      answers: hidden.map((a, i) => (i === 1 ? { ...a, by: "person" as const } : a)),
    };
    const sent = mockApi({
      "/api/game": { body: game([won, playing]) },
      "/api/game/guess": { body: game([won, wrong]) },
    });
    renderAt("/");
    expect(await screen.findByRole("img", { name: "3 of 3 tries left" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "two" }));
    expect(screen.getByRole("button", { name: "two" })).toHaveAttribute("aria-pressed", "true");
    expect(sent).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    expect(sent[1]).toEqual({ url: "/api/game/guess", body: { number: 12, round: 2, position: 1 } });
    expect(await screen.findByText("A person wrote that. Try again.")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "2 of 3 tries left" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "two" })).not.toBeInTheDocument();
    expect(screen.getByText("A person wrote this")).toBeInTheDocument();
  });

  it("keeps the choice when a guess doesn't go through", async () => {
    mockApi({ "/api/game": { body: game([playing]) }, "/api/game/guess": { status: 500, body: {} } });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "two" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    expect(await screen.findByText("That didn't go through. Try again.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "two" })).toHaveAttribute("aria-pressed", "true");
  });

  it("ends a round with its stars, the skill and every original, then goes on", async () => {
    const sent = mockApi({
      "/api/game": { body: game([playing]) },
      "/api/game/guess": { body: game([won]) },
      "/api/game/start": { body: game([won, { ...playing, question: "Vim or Emacs?" }]) },
    });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "robot" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    expect(await screen.findByRole("heading", { name: "Nice catch" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "2 of 3 stars" })).toBeInTheDocument();
    expect(screen.getByText(/34% of players caught it first try/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "humanizer" })).toHaveAttribute("href", "https://skill.test/");
    expect(screen.getByText("robot alone")).toBeInTheDocument();
    expect(screen.getByText("AI wrote this (Claude Sonnet 5.5)")).toBeInTheDocument();
    for (const text of texts.slice(0, 4)) {
      expect(screen.getByRole("link", { name: `author ${text}, 2010` })).toHaveAttribute(
        "href",
        `https://source.test/${text}`,
      );
    }
    await userEvent.click(screen.getByRole("button", { name: "Next round" }));
    expect(sent[2]).toEqual({ url: "/api/game/start", body: { number: 12, round: 2 } });
    expect(await screen.findByRole("heading", { name: "Vim or Emacs?" })).toBeInTheDocument();
  });

  it("goes from the last round to the day's score", async () => {
    mockApi({
      "/api/game": { body: game([won, won, won, won, playing]) },
      "/api/game/guess": { body: finished },
    });
    const { unmount } = renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "robot" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    await userEvent.click(await screen.findByRole("button", { name: "See your score" }));
    expect(screen.getByRole("heading", { name: "Well played" })).toBeInTheDocument();
    expect(screen.getByText("3:25")).toBeInTheDocument();
    expect(screen.getByText("#4")).toBeInTheDocument();
    expect(screen.getByText("More rounds soon")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in with GitHub" })).toBeInTheDocument();
    unmount();
  });

  it("doesn't ask a signed-in player to sign in, and lets them look back", async () => {
    mockApi({ "/api/game": { body: finished } });
    renderAt("/", me);
    await userEvent.click(await screen.findByRole("button", { name: "See round 5, Planning" }));
    await userEvent.click(screen.getByRole("button", { name: "Back to your score" }));
    expect(screen.getByRole("heading", { name: "Well played" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in with GitHub" })).not.toBeInTheDocument();
  });

  it("says so when there is no game", async () => {
    mockApi({ "/api/game": { status: 404, body: { error: "no_puzzle" } } });
    renderAt("/");
    expect(await screen.findByText("The first rounds are on their way.")).toBeInTheDocument();
  });

  it("offers another try when loading fails", async () => {
    mockApi({ "/api/game": [{ status: 500, body: {} }, { body: game([]) }] });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Play" })).toBeInTheDocument();
  });

  it("sends someone back from sign-in with a draft to Test a skill", async () => {
    mockApi({});
    keepDraft({ task: "Make a deck", prompt: "", mode: "test" });
    markSigningIn();
    renderAt("/");
    expect(await screen.findByText("the composer")).toBeInTheDocument();
  });

  it("sends a failed ChatGPT connection to Test a skill", async () => {
    mockApi({});
    renderAt("/?chatgpt=unavailable");
    expect(await screen.findByText("the composer")).toBeInTheDocument();
  });
});

describe("the game's leaderboard", () => {
  const board: GameBoard = {
    number: 12,
    day: "2026-12-28",
    today: [
      { rank: 1, login: "ada", stars: 15, rounds: [3, 3, 3, 3, 3], time_ms: 20000, streak: 5, you: false },
      { rank: 2, login: "octocat", stars: 9, rounds: [3, 2, 1, 0, 3], time_ms: 9000, streak: 1, you: true },
    ],
    streaks: [{ rank: 1, login: "ada", streak: 5, you: false }],
  };

  it("lists today's players in order, then streaks", async () => {
    mockApi({ "/api/game/leaderboard": { body: board } });
    renderAt("/leaderboard", me);
    const rows = await screen.findAllByRole("listitem");
    expect(rows[0]).toHaveTextContent(/1ada.*5 days.*15 stars0:20/);
    expect(rows[1]).toHaveTextContent(/2octocat You.*9 stars0:09/);
    await userEvent.click(screen.getByRole("button", { name: "Streaks" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("5 days")).toBeInTheDocument();
  });

  it("invites a first player", async () => {
    mockApi({ "/api/game/leaderboard": { body: { ...board, today: [] } } });
    renderAt("/leaderboard");
    expect(await screen.findByText(/Nobody has finished today's rounds yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in with GitHub" })).toBeInTheDocument();
  });
});
