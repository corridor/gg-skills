import { startLocalTurn, stopLocalTurn } from "./local";

type Call = { url: string; body?: Record<string, unknown> };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const claimed = { run_id: "r1", turn: 1, run: { workspace: "c", cli: "claude", model: "m", prompt: "Hi" } };

/** GG Skills and gg-login: every run prints one line, ends with the next of `exits`, and leaves `files`. */
function serve(exits: object[], files: Record<string, string | Uint8Array<ArrayBuffer>>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const { pathname, searchParams } = new URL(url, "http://site.test");
      if (pathname.endsWith("/claim")) return json(claimed);
      if (pathname.endsWith("/lines")) return json({ stored: 1 });
      if (pathname.endsWith("/done")) return json({ again: calls.at(-1)?.body?.error === "workspace_gone" });
      if (pathname === "/run") {
        const messages = [
          { type: "line", line: "hello" },
          { type: "exit", ...exits.shift() },
        ];
        return new Response(messages.map((m) => `${JSON.stringify(m)}\n`).join(""));
      }
      if (pathname === "/files")
        return json({ files: Object.keys(files).map((path) => ({ path, size: files[path].length })) });
      return new Response(files[searchParams.get("path") ?? ""]);
    }),
  );
  return calls;
}
const sentTo = (calls: Call[], step: string) =>
  calls.filter((c) => c.url.endsWith(`/${step}`)).map((c) => c.body);

afterEach(() => vi.unstubAllGlobals());

it("runs a claimed turn on gg-login and reports its lines and the text files it left", async () => {
  const calls = serve([{ exit_code: 0, error: null, version: "2.1" }], {
    "src/a.py": "\ufeffx = 1\n",
    "logo.png": new Uint8Array([0x89, 0x50, 0xff, 0]),
  });
  await startLocalTurn("one", 1);
  expect(sentTo(calls, "run")).toEqual([claimed.run]);
  expect(sentTo(calls, "lines")).toEqual([{ run_id: "r1", lines: ["hello"] }]);
  expect(sentTo(calls, "done")).toEqual([
    {
      run_id: "r1",
      exit_code: 0,
      error: null,
      version: "2.1",
      message: null,
      files: { "src/a.py": "\ufeffx = 1\n" },
      files_complete: true,
    },
  ]);
  // the page runs a turn once, however often it is asked to
  await startLocalTurn("one", 1);
  expect(sentTo(calls, "claim")).toHaveLength(1);
});

it("claims the turn again when gg-login no longer has its workspace", async () => {
  const calls = serve(
    [
      { exit_code: null, error: "workspace_gone" },
      { exit_code: 0, error: null },
    ],
    {
      "a.py": "1",
    },
  );
  await startLocalTurn("two", 1);
  expect(sentTo(calls, "claim")).toHaveLength(2);
  expect(sentTo(calls, "done").map((b) => b?.files)).toEqual([null, { "a.py": "1" }]);
});

it("doesn't take a file gg-login didn't list for one the AI deleted", async () => {
  const many = Object.fromEntries(Array.from({ length: 100 }, (_, i) => [`f${i}.py`, "1"]));
  const calls = serve([{ exit_code: 0, error: null }], many);
  await startLocalTurn("three", 1);
  expect(sentTo(calls, "done")[0]).toMatchObject({ files_complete: false });
});

it("reports nothing for a turn the visitor stopped", async () => {
  const calls = serve([{ exit_code: 0, error: null }], {});
  const turn = startLocalTurn("four", 1);
  stopLocalTurn("four");
  await turn;
  expect(sentTo(calls, "done")).toEqual([]);
});
