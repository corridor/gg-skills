import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import type { Leaderboard, Options } from "../api";
import { LeaderboardPage } from "./LeaderboardPage";

const options: Options = {
  siwc_enabled: false,
  harnesses: [
    { id: "claude-code", label: "Claude Code", models: ["Sonnet 5.5"] },
    { id: "codex", label: "Codex", models: ["GPT"] },
  ],
};

const entry = (name: string, rate: number, results = 30) => ({
  name,
  repo: `org/${name}`,
  source_url: `https://github.com/org/${name}`,
  rate,
  low: rate - 0.1,
  high: rate + 0.1,
  results,
  verdict: "",
});

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

function mockApi(board: (url: string) => Leaderboard | Promise<Response>, opts: Options = options) {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/options")) return json(opts);
      urls.push(url);
      const b = board(url);
      return b instanceof Promise ? b : json(b);
    }),
  );
  return urls;
}

const renderPage = () =>
  render(
    <MemoryRouter>
      <LeaderboardPage />
    </MemoryRouter>,
  );

describe("LeaderboardPage", () => {
  it("renders divider between 50% rows", async () => {
    mockApi(() => ({
      ranked: [entry("a", 0.71), entry("b", 0.55), entry("c", 0.48)],
      provisional: [],
    }));
    renderPage();
    await screen.findByText("a");
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    expect(within(rows[0]).getByText("71%")).toBeInTheDocument();
    expect(within(rows[1]).getByText("55%")).toBeInTheDocument();
    expect(rows[2]).toHaveTextContent("No skill · 50%");
    expect(within(rows[3]).getByText("48%")).toBeInTheDocument();
  });

  it("empty state", async () => {
    mockApi(() => ({
      ranked: [],
      provisional: [
        { name: "p", repo: "org/p", source_url: "https://github.com/org/p", results: 5, needed: 15 },
      ],
    }));
    renderPage();
    expect(
      await screen.findByText("No skill has 20 votes yet. Start a battle to get things going."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start a battle" })).toHaveAttribute("href", "/");
    expect(screen.getByText("Not enough votes yet")).toBeInTheDocument();
    expect(screen.getByText("15 more votes needed")).toBeInTheDocument();
  });

  it("harness toggle refetches with harness param", async () => {
    const urls = mockApi(() => ({ ranked: [entry("a", 0.6)], provisional: [] }));
    renderPage();
    await screen.findByText("a");
    await userEvent.click(await screen.findByRole("button", { name: "Codex" }));
    await waitFor(() => expect(urls.at(-1)).toContain("harness=codex"));
    expect(screen.getByRole("button", { name: "Codex" })).toHaveAttribute("aria-pressed", "true");
  });

  it("hides Codex when options lack it", async () => {
    mockApi(() => ({ ranked: [entry("a", 0.6)], provisional: [] }), {
      ...options,
      harnesses: [options.harnesses[0]],
    });
    renderPage();
    await screen.findByText("a");
    await screen.findByRole("button", { name: "Claude Code" });
    expect(screen.queryByRole("button", { name: "Codex" })).toBeNull();
  });

  it("ignores a stale response after a quick toggle", async () => {
    let releaseFirst: (r: Response) => void = () => {};
    let n = 0;
    mockApi((url) => {
      n += 1;
      if (n === 1) return new Promise<Response>((r) => (releaseFirst = r));
      return { ranked: [entry(url.includes("codex") ? "new" : "other", 0.6)], provisional: [] };
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Codex" }));
    await screen.findByText("new");
    releaseFirst(json({ ranked: [entry("stale", 0.9)], provisional: [] }));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("stale")).toBeNull();
    expect(screen.getByText("new")).toBeInTheDocument();
  });

  it("shows an error with Try again", async () => {
    let fail = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.startsWith("/api/options")) return json(options);
        return fail
          ? new Response(null, { status: 500 })
          : json({ ranked: [entry("a", 0.6)], provisional: [] });
      }),
    );
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load the leaderboard");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("a")).toBeInTheDocument();
  });
});
