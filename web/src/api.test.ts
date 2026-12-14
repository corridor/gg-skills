import { ApiError, getMe, openChatStream, signIn } from "./api";
import { keepDraft, returnedDraft } from "./draft";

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

test("openChatStream passes chat and status events to the callbacks", () => {
  const onEvent = vi.fn();
  const onStatus = vi.fn();
  openChatStream("b1", onEvent, onStatus);
  const src = FakeEventSource.last;
  expect(src.url).toBe("/api/chats/b1/stream");
  const event = { id: 1, side: "a", turn: 1, kind: "text", payload: {} };
  src.emit("chat", event);
  src.emit("status", { status: "running", queue_position: 0 });
  expect(onEvent).toHaveBeenCalledWith(event);
  expect(onStatus).toHaveBeenCalledWith({ status: "running", queue_position: 0 });
  expect(src.closed).toBe(false);
});

test("the returned function closes the stream", () => {
  const close = openChatStream("b1", vi.fn(), vi.fn());
  close();
  expect(FakeEventSource.last.closed).toBe(true);
});

test("the stream closes itself on a final status", () => {
  const onStatus = vi.fn();
  openChatStream("b1", vi.fn(), onStatus);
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

test("signing in marks the trip, so the start page brings the kept draft back", () => {
  const draft = { task: "Make a pitch deck", prompt: "", mode: "test" as const };
  keepDraft(draft);
  const error = vi.spyOn(console, "error").mockImplementation(() => {}); // jsdom can't navigate
  signIn();
  error.mockRestore();
  expect(returnedDraft()).toEqual(draft);
});
