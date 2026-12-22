import { ApiError, getMe } from "./api";

afterEach(() => vi.unstubAllGlobals());

test("a non-2xx response throws ApiError with status and body", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ error: "login_required" }), { status: 401 })),
  );
  const err = await getMe().catch((e) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err.status).toBe(401);
  expect(err.code).toBe("login_required");
});
