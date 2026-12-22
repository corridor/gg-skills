import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { Me } from "../api";
import type { ProblemSummary } from "../rounds";
import { RoundsPage } from "./RoundsPage";

const problem = (over: Partial<ProblemSummary>): ProblemSummary => ({
  slug: "maze",
  number: 1,
  title: "Maze solver",
  difficulty: "medium",
  language: "python",
  summary: "Fix the maze solver.",
  interview: { company: "Meta", round: "AI coding round", minutes: 60, reports: 15, url: "https://x.test" },
  source: null,
  started: false,
  seconds: null,
  ...over,
});

const PROBLEMS = [
  problem({ seconds: 1421, started: true }),
  problem({
    slug: "cards",
    number: 2,
    title: "Cards that make 15",
    interview: { company: "Meta", round: "AI coding round", minutes: 60, reports: 7, url: "https://x.test" },
    started: true,
  }),
  problem({
    slug: "tinydb",
    number: 3,
    title: "Wrong search results",
    interview: { company: "Stripe", round: "Bug squash", minutes: 45 },
    source: { name: "TinyDB", url: "https://github.com/msiemens/tinydb", license: "MIT", stars: 7591 },
  }),
];

function renderPage(me: Me | null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ problems: PROBLEMS }), { status: 200 })),
  );
  render(
    <MemoryRouter initialEntries={["/rounds"]}>
      <Routes>
        <Route element={<Outlet context={{ me, meReady: true, signOut: () => {} } as ShellContext} />}>
          <Route path="rounds" element={<RoundsPage />} />
          <Route path="rounds/:slug" element={<p>a round</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

const rounds = () =>
  within(screen.getByRole("region", { name: /rounds$/ }))
    .getAllByRole("link")
    .map((a) => a.getAttribute("href"));

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

it("shows a card per company with its true counts", async () => {
  renderPage(null);
  const companies = within(screen.getByRole("region", { name: "Companies" }));
  expect(await companies.findByText("2 rounds, 22 reports")).toBeInTheDocument();
  expect(companies.getByRole("link", { name: /Stripe.*1 round$/ })).toHaveAttribute("href", "/rounds/tinydb");
  // nothing there yet: a card, not a link
  expect(companies.getAllByText("Next up")).toHaveLength(2);
  expect(companies.queryByRole("link", { name: /Google/ })).not.toBeInTheDocument();
});

it("lists rounds in real projects first, and says where each is from", async () => {
  renderPage({ name: "Ada" } as Me);
  expect(
    await screen.findByText("Stripe bug squash practice, in TinyDB (7.6k stars on GitHub)"),
  ).toBeInTheDocument();
  expect(rounds()).toEqual(["/rounds/tinydb", "/rounds/maze", "/rounds/cards"]);
  expect(screen.getByText("23:41")).toBeInTheDocument();
  expect(screen.getByText("Started")).toBeInTheDocument();
});

it("shows one company's rounds from its card, and all of them again", async () => {
  renderPage(null);
  await userEvent.click(await screen.findByRole("button", { name: /Meta/ }));
  expect(screen.getByRole("heading", { name: "Meta rounds" })).toBeInTheDocument();
  expect(rounds()).toEqual(["/rounds/maze", "/rounds/cards"]);
  await userEvent.click(screen.getByRole("button", { name: "Show all" }));
  expect(rounds()).toHaveLength(3);
});

it("has the site's menu across the top, with sign in", async () => {
  renderPage(null);
  await screen.findByText("Maze solver");
  const menu = within(screen.getByRole("navigation", { name: "Main" }));
  expect(menu.getAllByRole("link").map((a) => a.textContent)).toEqual(["Play", "Repo rounds", "Skills"]);
  expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/signin");
});
