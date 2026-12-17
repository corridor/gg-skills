import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import type { ShellContext } from "../App";
import type { Me } from "../api";
import { keepDraft, markSigningIn, returnedDraft } from "../draft";
import { SignInPage } from "../pages/SignInPage";

const newcomer = { name: null, github_login: null, suggested_name: "Ann" } as Me;
const all = { google: true, github: true, email: true };

function Shell({ first, accounts }: { first: Me | null; accounts: Me[] }) {
  const [me, setMe] = useState(first);
  const refreshMe = () => setMe(accounts.shift() ?? null);
  return <Outlet context={{ me, meReady: true, refreshMe } as ShellContext} />;
}

type Answer = { status?: number; body: unknown };

/** The sign-in page in a shell that learns who is signed in from `accounts`, one per refresh. */
function open(
  answers: Record<string, Answer | Answer[]>,
  accounts: Me[] = [],
  first: Me | null = null,
  state: { from?: string } = { from: "/leaderboard" },
) {
  const sent: [string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.body) sent.push([url, JSON.parse(String(init.body))]);
      const found = answers[url];
      const { status = 200, body } = (Array.isArray(found) ? found.shift() : found) ?? {
        status: 500,
        body: {},
      };
      return new Response(JSON.stringify(body), { status });
    }),
  );
  render(
    <MemoryRouter initialEntries={[{ pathname: "/signin", state }]}>
      <Routes>
        <Route element={<Shell first={first} accounts={accounts} />}>
          <Route path="signin" element={<SignInPage />} />
          <Route path="leaderboard" element={<p>the leaderboard</p>} />
          <Route path="test" element={<p>the composer</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  return sent;
}
afterEach(() => vi.unstubAllGlobals());

const askForCode = async () => {
  await userEvent.type(await screen.findByRole("textbox", { name: "Your email" }), "ann@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Get a code" }));
};

test("an email, its code and a name sign someone in, and take them back", async () => {
  const sent = open(
    {
      "/auth/methods": { body: all },
      "/auth/email/send": { body: {} },
      "/auth/email/verify": [{ status: 400, body: { error: "wrong_code" } }, { body: {} }],
      "/api/me/name": { body: {} },
    },
    [newcomer, { ...newcomer, name: "Ann Lee" }],
  );
  await askForCode();
  const code = await screen.findByRole("textbox", { name: "Enter the code sent to ann@example.com" });
  expect(code).toHaveFocus();
  // the last digit sends it
  await userEvent.type(code, "123456");
  expect(await screen.findByRole("alert")).toHaveTextContent("That code doesn't match.");
  expect(code).toHaveValue("");
  await userEvent.click(code);
  await userEvent.paste("654 321");
  const name = await screen.findByRole("textbox", { name: "Your name" });
  expect(name).toHaveValue("Ann");
  await userEvent.type(name, " Lee");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("the leaderboard")).toBeInTheDocument();
  expect(sent).toEqual([
    ["/auth/email/send", { email: "ann@example.com" }],
    ["/auth/email/verify", { code: "123456" }],
    ["/auth/email/verify", { code: "654321" }],
    ["/api/me/name", { name: "Ann Lee" }],
  ]);
});

test("signing in from Test a skill goes back there, unless a link named another page", async () => {
  keepDraft({ task: "Make a deck", prompt: "", mode: "test" });
  markSigningIn();
  open({}, [], { ...newcomer, name: "Ann" }, {});
  expect(await screen.findByText("the composer")).toBeInTheDocument();
  expect(returnedDraft()).toMatchObject({ task: "Make a deck" });
  cleanup();
  open({}, [], { ...newcomer, name: "Ann" });
  expect(await screen.findByText("the leaderboard")).toBeInTheDocument();
  expect(returnedDraft()).toBeNull();
});

test("offers only the ways that are set up", async () => {
  open({ "/auth/methods": { body: { google: false, github: true, email: false } } });
  expect(await screen.findByRole("link", { name: "Continue with GitHub" })).toHaveAttribute(
    "href",
    "/auth/github/login",
  );
  expect(screen.queryByRole("link", { name: "Continue with Google" })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});

test("says why a code wasn't sent, and can go back for another", async () => {
  open({
    "/auth/methods": { body: all },
    "/auth/email/send": [
      { status: 429, body: { error: "too_many_codes" } },
      { body: { local_code: "042042" } },
    ],
  });
  await askForCode();
  expect(await screen.findByRole("alert")).toHaveTextContent("Too many codes for now.");
  await userEvent.click(screen.getByRole("button", { name: "Get a code" }));
  expect(await screen.findByText(/The code is 042042/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /get a new code/ }));
  expect(await screen.findByRole("link", { name: "Continue with Google" })).toBeInTheDocument();
});

test("someone back from Google for the first time only chooses a name", async () => {
  open({}, [], newcomer);
  expect(await screen.findByRole("textbox", { name: "Your name" })).toHaveValue("Ann");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
