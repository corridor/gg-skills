import { ApiError, getMe, openBattleStream } from "./api";

class FakeEventSource {
  static last: FakeEventSource;
  closed = false;
  listeners: Record<string, (e: MessageEvent<string>) => void> = {};
  constructor(public url: string) {
    FakeEventSource.last = this;
  }
  addEventListener(name: string, fn: (e: MessageEvent<string>) => void) {
    this.listeners[name] = fn;
  }
  close() {
    this.closed = true;
  }
  emit(name: string, data: unknown) {
    this.listeners[name]?.({ data: JSON.stringify(data) } as MessageEvent<string>);
  }
}

beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
afterEach(() => vi.unstubAllGlobals());

test("openBattleStream passes battle and status events to the callbacks", () => {
  const onEvent = vi.fn();
  const onStatus = vi.fn();
  openBattleStream("b1", onEvent, onStatus);
  const src = FakeEventSource.last;
  expect(src.url).toBe("/api/battles/b1/stream");
  const event = { id: 1, side: "a", turn: 1, kind: "text", payload: {} };
  src.emit("battle", event);
  src.emit("status", { status: "running", queue_position: 0 });
  expect(onEvent).toHaveBeenCalledWith(event);
  expect(onStatus).toHaveBeenCalledWith({ status: "running", queue_position: 0 });
  expect(src.closed).toBe(false);
});

test("the returned function closes the stream", () => {
  const close = openBattleStream("b1", vi.fn(), vi.fn());
  close();
  expect(FakeEventSource.last.closed).toBe(true);
});

test("the stream closes itself on a final status", () => {
  const onStatus = vi.fn();
  openBattleStream("b1", vi.fn(), onStatus);
  FakeEventSource.last.emit("status", { status: "ready", queue_position: 0 });
  expect(FakeEventSource.last.closed).toBe(false);
  FakeEventSource.last.emit("status", { status: "voted", queue_position: 0 });
  expect(onStatus).toHaveBeenCalledTimes(2);
  expect(FakeEventSource.last.closed).toBe(true);
});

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
