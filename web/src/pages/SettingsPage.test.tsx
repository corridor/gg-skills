import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { AdminSpend, Me, Spend, Usage } from "../api";
import { SettingsPage } from "./SettingsPage";

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
const spend = (cost_usd: number, input_tokens = 1000): Spend => ({
  input_tokens,
  cache_read_tokens: 200,
  output_tokens: 300,
  cost_usd,
});
const me = (is_admin: boolean): Me => ({
  name: "ana",
  github_login: "ana",
  is_admin,
  consented: true,
  chatgpt_connected: false,
  chatgpt_welcome_pending: false,
});

function mockApi(usage: Usage, site?: AdminSpend) {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(url);
      if (url === "/api/me/usage") return json(usage);
      if (url === "/api/admin/spend" && site) return json(site);
      return new Response(JSON.stringify({ error: "admin_only" }), { status: 403 });
    }),
  );
  return urls;
}

function renderPage(user: Me) {
  const context: ShellContext = {
    me: user,
    signOut: () => {},
    onDisconnect: () => {},
    refreshMe: () => {},
    refreshChats: () => {},
  };
  render(
    <MemoryRouter>
      <Routes>
        <Route element={<Outlet context={context} />}>
          <Route path="/" element={<SettingsPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

const resets = "2026-12-07T00:00:00+00:00";

describe("SettingsPage", () => {
  it("shows a visitor only their meter, and never asks for site spend", async () => {
    const urls = mockApi({ limited: true, used: 0.25, resets_at: resets });
    renderPage(me(false));
    expect(await screen.findByRole("progressbar", { name: "Daily limit used" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );
    expect(screen.queryByText("Site spending")).not.toBeInTheDocument();
    expect(screen.queryByText("Admin")).not.toBeInTheDocument();
    expect(urls).not.toContain("/api/admin/spend");
  });

  it("shows an admin exact costs and tokens, for them and the whole site", async () => {
    mockApi(
      {
        limited: false,
        resets_at: resets,
        today: spend(0.0412),
        this_month: spend(1.5, 9000),
        all_time: spend(2.25, 19000),
        by_model: [{ model: "gemini-4-hydrogen", ...spend(2.25) }],
      },
      {
        ceiling_usd: 50,
        resets_at: resets,
        today: spend(12.4031, 2_000_000),
        this_month: spend(30),
        all_time: spend(40),
        by_model: [{ model: "gemini-4-neon", ...spend(40, 2_000_000) }],
        top_users: [{ name: "vic", chats: 3, ...spend(7.5) }],
        finder: { today: spend(0.0031), this_month: spend(0.25), all_time: spend(0.5) },
      },
    );
    renderPage(me(true));

    expect(await screen.findByText("Admin")).toBeInTheDocument();
    const mine = screen.getByRole("region", { name: "Your spending" });
    expect(within(mine).getByText("$0.0412")).toBeInTheDocument(); // four decimals, so small costs aren't $0.00
    expect(within(mine).getByText("1,500 tokens")).toBeInTheDocument();

    const site = await screen.findByRole("region", { name: "Site spending" });
    expect(within(site).getByText("$12.4031")).toBeInTheDocument();
    expect(within(site).getByText("of $50.00 daily cap")).toBeInTheDocument();
    expect(within(site).getByRole("progressbar", { name: "Daily cap used" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );
    const models = within(site).getByRole("table", { name: "Site spending by model" });
    expect(within(models).getByText("gemini-4-neon")).toBeInTheDocument();
    expect(within(models).getByText("2,000,000")).toBeInTheDocument();
    expect(within(site).getByText("$0.0031")).toBeInTheDocument();
    const visitors = within(site).getByRole("table", { name: "Top visitors this month" });
    expect(within(visitors).getByText("vic")).toBeInTheDocument();
    expect(within(visitors).getByText("$7.5000")).toBeInTheDocument();
  });
});
