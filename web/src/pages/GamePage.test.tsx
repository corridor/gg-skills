import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { BetterPlay, Game, GameAnswer, GameBoard, GamePlay, ImposterPlay, Me } from "../api";
import { keepDraft, markSigningIn } from "../draft";
import { GameLeaderboardPage } from "./GameLeaderboardPage";
import { HomePage } from "./GamePage";

const me = { name: "octocat", github_login: "octocat" } as Me;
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
const playing: ImposterPlay = {
  kind: "imposter",
  question: "Tabs or spaces?",
  year: 2010,
  answers: hidden,
  tries: 0,
  max_tries: 2,
  elapsed_ms: 5000,
  done: false,
  paused: false,
  found: null,
  stars: null,
  max_stars: 2,
  reveal: null,
};
const won: ImposterPlay = {
  ...playing,
  answers: open,
  tries: 2,
  elapsed_ms: 41000,
  done: true,
  paused: false,
  found: true,
  stars: 1,
  reveal: {
    with_skill: true,
    skill: { name: "humanizer", url: "https://skill.test/", does: "makes AI text sound human" },
    model: "Claude Sonnet 5.5",
    first_try_rate: 0.34,
  },
};
const comparing: BetterPlay = {
  kind: "better",
  question: "Explain DNS",
  answers: [
    { text: "short", by: null },
    { text: "long", by: null },
  ],
  tries: 0,
  elapsed_ms: 5000,
  done: false,
  paused: false,
  found: null,
  stars: null,
  max_stars: 0,
  favorite: null,
  reveal: null,
};
const compared: BetterPlay = {
  ...comparing,
  favorite: 0,
  answers: [
    { text: "short", by: "skill" },
    { text: "long", by: "plain" },
  ],
  tries: 1,
  done: true,
  stars: 0,
  reveal: {
    skill: { name: "caveman", url: "https://caveman.test/", does: "cuts the fluff" },
    model: "Claude Sonnet 5.5",
    liked_rate: 0.68,
  },
};
const CATEGORIES = ["Design", "Docs", "DevOps", "Testing", "Planning"];
const game = (plays: (GamePlay | null)[], more: Partial<Game> = {}): Game => ({
  number: 12,
  day: "2026-12-28",
  next_at: null,
  streak: 0,
  rounds: CATEGORIES.map((category, i) => ({
    kind: plays[i]?.kind ?? (i % 2 ? "better" : "imposter"),
    category: plays[i] ? category : null,
    play: plays[i] ?? null,
  })),
  result: null,
  ...more,
});
const finished = game([won, won, won, won, won], {
  streak: 3,
  result: { stars: 5, max_stars: 10, time_ms: 205000, rank: 4 },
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

beforeEach(() => {
  // browsers have begun to return a promise here
  vi.stubGlobal(
    "scrollTo",
    vi.fn(async () => {}),
  );
  // a player who has had the story and both hints
  localStorage.setItem("ggskills.prologue", "1");
  localStorage.setItem("ggskills.hint.imposter", "1");
  localStorage.setItem("ggskills.hint.better", "1");
});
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
      "/api/game": { body: game([]) },
      "/api/game/start": { body: game([playing]) },
    });
    renderAt("/");
    expect(await screen.findByRole("link", { name: "Leaderboard" })).toBeInTheDocument();
    expect(sent.map((s) => s.url)).toEqual(["/api/game"]);
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(sent[1]).toEqual({ url: "/api/game/start", body: { number: 12, round: 1 } });
    expect(await screen.findByRole("heading", { name: /Tabs or spaces/ })).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent("0:05");
    expect(screen.getByRole("img", { name: "Round 1 of 5" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick the one by AI" })).toBeDisabled();
  });

  it("picks up at the next round", async () => {
    const sent = mockApi({
      "/api/game": { body: game([won, compared]) },
      "/api/game/start": { body: game([won, compared, playing]) },
    });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(sent[1].body).toEqual({ number: 12, round: 3 });
  });

  it("starts with either game, and the rest follow", async () => {
    const sent = mockApi({
      "/api/game": { body: game([]) },
      "/api/game/start": [{ body: game([null, comparing]) }, { body: game([null, compared, playing]) }],
      "/api/game/guess": { body: game([null, compared]) },
    });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Pick your partner" }));
    await userEvent.click(await screen.findByRole("button", { name: "long" }));
    await userEvent.click(screen.getByRole("button", { name: "This one is better" }));
    await userEvent.click(await screen.findByRole("button", { name: "Next round" }));
    expect(await screen.findByRole("heading", { name: /Tabs or spaces/ })).toBeInTheDocument();
    expect(sent.filter((s) => s.url.endsWith("start")).map((s) => s.body)).toEqual([
      { number: 12, round: 2 },
      { number: 12, round: 3 },
    ]);
  });

  it("goes round to what was skipped, and closes a game that is done", async () => {
    const sent = mockApi({
      "/api/game": { body: game([null, compared, won, compared, won]) },
      "/api/game/start": { body: game([playing, compared, won, compared, won]) },
    });
    renderAt("/");
    expect(
      await screen.findByRole("button", { name: "Pick your partner, 2 of 2 rounds done" }),
    ).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Imposter, 2 of 3 rounds done" }));
    expect(sent[1].body).toEqual({ number: 12, round: 1 });
  });

  it("tells the story once, a line at a time, and then shows Play", async () => {
    localStorage.clear();
    mockApi({ "/api/game": { body: game([]) } });
    const { unmount } = renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "The year is 2035." }));
    expect(screen.queryByRole("button", { name: "Play" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /AI imposters are everywhere/ }));
    await userEvent.click(screen.getByRole("button", { name: /The human race is trusting you/ }));
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
    unmount();
    renderAt("/");
    expect(await screen.findByRole("button", { name: "Play" })).toBeInTheDocument();
  });

  it("goes through the story by itself", async () => {
    localStorage.clear();
    mockApi({ "/api/game": { body: game([]) } });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      renderAt("/");
      await screen.findByText("The year is 2035.");
      for (let i = 0; i < 3; i++) await act(() => vi.advanceTimersByTimeAsync(4300));
      expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says once what to do in each game, before its clock starts", async () => {
    localStorage.removeItem("ggskills.hint.imposter");
    localStorage.removeItem("ggskills.hint.better");
    const sent = mockApi({
      "/api/game": { body: game([]) },
      "/api/game/start": [{ body: game([playing]) }, { body: game([won, comparing]) }],
      "/api/game/guess": { body: game([won]) },
    });
    const { unmount } = renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Play" }));
    expect(screen.getByText("One of the five answers was written by AI. Find it.")).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    await userEvent.click(await screen.findByRole("button", { name: "robot" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    await userEvent.click(await screen.findByRole("button", { name: "Next round" }));
    expect(screen.getByText("Choose the answer you think is better.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByRole("heading", { name: "Explain DNS" })).toBeInTheDocument();
    unmount();

    mockApi({ "/api/game": { body: game([]) }, "/api/game/start": { body: game([playing]) } });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Play" }));
    expect(await screen.findByRole("heading", { name: /Tabs or spaces/ })).toBeInTheDocument();
  });

  it("pauses a round and picks it up again", async () => {
    const sent = mockApi({
      "/api/game": { body: game([playing]) },
      "/api/game/pause": { body: game([{ ...playing, paused: true, question: "", answers: [] }]) },
      "/api/game/start": { body: game([playing]) },
    });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Pause and continue later" }));
    await userEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: /Tabs or spaces/ })).toBeInTheDocument();
    expect(sent.slice(1)).toEqual([
      { url: "/api/game/pause", body: { number: 12, round: 1 } },
      { url: "/api/game/start", body: { number: 12, round: 1 } },
    ]);
  });

  it("stops between rounds without pausing anything", async () => {
    const sent = mockApi({
      "/api/game": { body: game([playing]) },
      "/api/game/guess": { body: game([won]) },
    });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "robot" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    await screen.findByRole("heading", { name: "Got it, just in time" });
    await userEvent.click(screen.getByRole("button", { name: "Pause and continue later" }));
    expect(screen.getByRole("button", { name: "Continue" })).toBeInTheDocument();
    expect(sent).toHaveLength(2);
  });

  it("takes one vote, then says which answer had the skill", async () => {
    const sent = mockApi({
      "/api/game": { body: game([won, comparing]) },
      "/api/game/guess": { body: game([won, compared]) },
    });
    renderAt("/");
    expect(await screen.findByRole("heading", { name: "Explain DNS" })).toBeInTheDocument();
    // a vote isn't a race, and nothing says yet that a skill is involved
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
    expect(screen.queryByText(/skill/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick the better one" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "short" }));
    await userEvent.click(screen.getByRole("button", { name: "This one is better" }));
    expect(
      await screen.findByRole("heading", { name: "You picked the one with a skill" }),
    ).toBeInTheDocument();
    expect(sent.slice(1).map((s) => s.body)).toEqual([{ number: 12, round: 2, position: 0, turn: 0 }]);
    expect(screen.getByText("Your pick")).toBeInTheDocument();
    expect(screen.getByText("With caveman")).toBeInTheDocument();
    expect(screen.getByText("Without a skill")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "caveman" })).toHaveAttribute("href", "https://caveman.test/");
    expect(screen.getByText("68% of players picked the one with the skill.")).toBeInTheDocument();
    // there was no right answer, so there are no stars to win
    expect(screen.queryByRole("img", { name: /stars?$/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next round" })).toBeInTheDocument();
  });

  it("can be played from the keyboard", async () => {
    const sent = mockApi({
      "/api/game": { body: game([playing]) },
      "/api/game/guess": { body: game([won]) },
      "/api/game/start": { body: game([won, comparing]) },
    });
    renderAt("/");
    await screen.findByRole("button", { name: "two" });
    await userEvent.keyboard("9{Enter}");
    expect(sent).toHaveLength(1);
    await userEvent.keyboard("2");
    expect(screen.getByRole("button", { name: "two" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.keyboard("5{Enter}");
    expect(await screen.findByRole("heading", { name: "Got it, just in time" })).toBeInTheDocument();
    expect(sent[1].body).toEqual({ number: 12, round: 1, position: 4, turn: 0 });
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "Explain DNS" })).toBeInTheDocument();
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
    expect(await screen.findByText("2 tries left")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "two" }));
    expect(screen.getByRole("button", { name: "two" })).toHaveAttribute("aria-pressed", "true");
    expect(sent).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    expect(sent[1]).toEqual({ url: "/api/game/guess", body: { number: 12, round: 2, position: 1, turn: 0 } });
    expect(await screen.findByText("That was a person. Try again")).toBeInTheDocument();
    expect(screen.getByText("1 try left")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "two" })).not.toBeInTheDocument();
    expect(screen.getByText("Person")).toBeInTheDocument();
  });

  it("keeps the choice when a guess doesn't go through", async () => {
    mockApi({ "/api/game": { body: game([playing]) }, "/api/game/guess": { status: 500, body: {} } });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "two" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    expect(await screen.findByText("Didn't go through. Try again")).toBeInTheDocument();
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
    expect(await screen.findByRole("heading", { name: "Got it, just in time" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "1 of 2 stars" })).toBeInTheDocument();
    expect(screen.getByText(/34% of players caught it first try/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "humanizer" })).toHaveAttribute("href", "https://skill.test/");
    expect(screen.getByText("AI made this (Claude Sonnet 5.5)")).toBeInTheDocument();
    for (const text of texts.slice(0, 4)) {
      expect(screen.getByRole("link", { name: `author ${text}, 2010` })).toHaveAttribute(
        "href",
        `https://source.test/${text}`,
      );
    }
    await userEvent.click(screen.getByRole("button", { name: "Next round" }));
    expect(sent[2]).toEqual({ url: "/api/game/start", body: { number: 12, round: 2 } });
    expect(await screen.findByRole("heading", { name: /Vim or Emacs/ })).toBeInTheDocument();
  });

  it("goes from the last round to the day's score", async () => {
    mockApi({
      "/api/game": { body: game([won, won, won, won, playing]) },
      "/api/game/guess": { body: finished },
      "/auth/methods": { body: { google: true, github: true, email: true } },
    });
    const { unmount } = renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "robot" }));
    await userEvent.click(screen.getByRole("button", { name: "This is the AI" }));
    await userEvent.click(await screen.findByRole("button", { name: "See your score" }));
    expect(screen.getByRole("heading", { name: "Well played" })).toBeInTheDocument();
    expect(screen.getByText("3:25")).toBeInTheDocument();
    expect(screen.getByText("#4")).toBeInTheDocument();
    expect(screen.getByText("More rounds soon")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "You'd be #4 this week" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Continue with Google" })).toBeInTheDocument();
    unmount();
  });

  it("doesn't ask a signed-in player to sign in, and lets them look back", async () => {
    mockApi({ "/api/game": { body: finished } });
    renderAt("/", me);
    await userEvent.click(await screen.findByRole("button", { name: "See round 5, Planning" }));
    await userEvent.click(screen.getByRole("button", { name: "Back to your score" }));
    expect(screen.getByRole("heading", { name: "Well played" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Sign in" })).not.toBeInTheDocument();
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

  it("is still the game for someone who gave up on signing in", async () => {
    mockApi({
      "/api/game": { body: game([]) },
      "/api/game/leaderboard": { body: { days_left: 4, rows: [], levels: [] } },
    });
    keepDraft({ task: "Make a deck", prompt: "", mode: "test" });
    markSigningIn();
    renderAt("/leaderboard");
    await userEvent.click(await screen.findByRole("link", { name: "Be the first" }));
    expect(await screen.findByRole("button", { name: "Play" })).toBeInTheDocument();
  });

  it("sends a failed ChatGPT connection to Test a skill", async () => {
    mockApi({});
    renderAt("/?chatgpt=unavailable");
    expect(await screen.findByText("the composer")).toBeInTheDocument();
  });
});

describe("the game's leaderboard", () => {
  const row = (rank: number, name: string, more: Partial<GameBoard["rows"][0]> = {}) => ({
    rank,
    name,
    points: 2000 - rank * 100,
    streak: 1,
    level: "Agent",
    you: false,
    ...more,
  });
  const board: GameBoard = {
    days_left: 4,
    rows: [
      row(1, "ada", { streak: 5, level: "Detective" }),
      row(2, "bob"),
      row(3, "cy"),
      row(4, "dee"),
      row(11, "eve"),
      row(12, "octocat", { you: true }),
    ],
    levels: [
      { name: "Recruit", points: 0 },
      { name: "Agent", points: 300 },
    ],
  };

  it("puts the week's first three on a podium, and the player where they are", async () => {
    mockApi({ "/api/game/leaderboard": { body: board } });
    renderAt("/leaderboard", me);
    const [podium, rest] = await screen.findAllByRole("list");
    expect(screen.getByText("4 days left")).toBeInTheDocument();
    expect(within(podium).getAllByRole("listitem")).toHaveLength(3);
    expect(within(podium).getAllByRole("listitem")[0]).toHaveTextContent(
      /ada.*Detective.*1,900 points.*5 days in a row/,
    );
    const rows = within(rest).getAllByRole("listitem");
    expect(rows.map((r) => r.className)).toEqual(["", "after-gap", "you"]);
    expect(rows[2]).toHaveTextContent(/12octocatYouAgent.*800 points/);
    expect(screen.getByRole("list", { name: /Levels/ })).toHaveTextContent("Recruit0Agent300");
  });

  it("invites a first player", async () => {
    mockApi({ "/api/game/leaderboard": { body: { ...board, rows: [] } } });
    renderAt("/leaderboard");
    expect(await screen.findByRole("link", { name: "Be the first" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/signin");
  });
});
