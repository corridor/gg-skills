import {
  buildTree,
  byFile,
  changedFiles,
  clock,
  expected,
  firstFile,
  languageOf,
  lineDelta,
  newPathProblem,
  openChatStream,
  origin,
  shareText,
  stars,
  type TestResult,
  type TestStatus,
  testName,
} from "./rounds";

describe("buildTree", () => {
  it("puts folders first and sorts each level", () => {
    const tree = buildTree(["src/b.py", "README.md", "src/a.py", "tests/test_a.py", "src/util/x.py"]);
    expect(tree.map((n) => n.name)).toEqual(["src", "tests", "README.md"]);
    const src = tree[0];
    expect(src.children?.map((n) => n.name)).toEqual(["util", "a.py", "b.py"]);
    expect(src.children?.[0].children?.[0]).toEqual({ name: "x.py", path: "src/util/x.py" });
  });
});

describe("languageOf", () => {
  it("names the editor language from the extension", () => {
    expect(languageOf("ledger/store.py")).toBe("python");
    expect(languageOf("src/limiter.ts")).toBe("typescript");
    expect(languageOf("package.json")).toBe("json");
    expect(languageOf("README.md")).toBe("markdown");
    expect(languageOf("Makefile")).toBe("plaintext");
    expect(languageOf(".gitignore")).toBe("plaintext");
  });
});

describe("changedFiles", () => {
  it("lists what was added, changed and removed, in path order", () => {
    expect(
      changedFiles({ "a.py": "1", "b.py": "2", "c.py": "3" }, { "a.py": "1", "b.py": "two", "d.py": "4" }),
    ).toEqual([
      { path: "b.py", before: "2", after: "two" },
      { path: "c.py", before: "3", after: null },
      { path: "d.py", before: null, after: "4" },
    ]);
  });
});

describe("lineDelta", () => {
  it("counts lines added and removed", () => {
    expect(lineDelta("a\nb\nc", "a\nB\nc\nd")).toEqual({ added: 2, removed: 1 });
    expect(lineDelta(null, "x\ny")).toEqual({ added: 2, removed: 0 });
    expect(lineDelta("x", null)).toEqual({ added: 0, removed: 1 });
  });
});

describe("clock", () => {
  it("shows m:ss, and h:mm:ss past an hour", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(65.9)).toBe("1:05");
    expect(clock(3600 + 62)).toBe("1:01:02");
    expect(clock(-5)).toBe("0:00");
  });
});

describe("newPathProblem", () => {
  it("takes a plain relative path that isn't there yet", () => {
    expect(newPathProblem("src/new.py", { "src/a.py": "" })).toBeNull();
    expect(newPathProblem("  ", {})).toMatch(/Type a path/);
    expect(newPathProblem("/etc/passwd", {})).toMatch(/relative path/);
    expect(newPathProblem("a/../b.py", {})).toMatch(/relative path/);
    expect(newPathProblem("a//b.py", {})).toMatch(/relative path/);
    expect(newPathProblem("src/a.py", { "src/a.py": "" })).toMatch(/already exists/);
  });
});

describe("firstFile", () => {
  it("opens a Markdown README, else the first file of real code", () => {
    expect(firstFile({ "a.py": "", "README.md": "" })).toBe("README.md");
    expect(
      firstFile({
        "README.rst": "",
        "tests/test_queries.py": "",
        "tinydb/__init__.py": "",
        "tinydb/database.py": "",
        "tinydb/queries.py": "",
      }),
    ).toBe("tinydb/database.py");
    expect(firstFile({ LICENSE: "" })).toBe("LICENSE");
    expect(firstFile({})).toBeNull();
  });
});

describe("where a round is from", () => {
  const stripe = { company: "Stripe", round: "Bug squash", minutes: 45 };
  const meta = { company: "Meta", round: "AI coding round", minutes: 60, reports: 15, url: "https://x.test" };
  const tinydb = { name: "TinyDB", url: "https://github.com/msiemens/tinydb", license: "MIT", stars: 7591 };
  const summary = "Fix it.";

  it("names the project, and says practice unless candidates reported the question", () => {
    expect(origin({ interview: stripe, source: tinydb, summary })).toBe(
      "Stripe bug squash practice, in TinyDB (7.6k stars on GitHub)",
    );
    expect(origin({ interview: null, source: { ...tinydb, stars: undefined }, summary })).toBe("In TinyDB");
    expect(origin({ interview: meta, source: null, summary })).toBe("15 candidates reported it");
    expect(origin({ interview: { ...meta, reports: 1 }, source: null, summary })).toBe(
      "1 candidate reported it",
    );
    expect(origin({ interview: stripe, source: null, summary })).toBe(summary);
  });

  it("says asked at a company in a shared result only when candidates reported it", () => {
    const result = {
      agent: false,
      skills: [],
      seconds: 62,
      parts: [{ title: "Fix it", tries: [false, true], seconds: 62 }],
    };
    const head = (over: { interview: typeof stripe | null; source: typeof tinydb | null }) =>
      shareText({ slug: "s", title: "T", ...over }, result, "https://gg.test").split("\n")[0];
    expect(head({ interview: stripe, source: tinydb })).toBe("GG Skills: T, a bug in TinyDB");
    expect(head({ interview: meta, source: null })).toBe("GG Skills: T, asked at Meta");
    expect(head({ interview: stripe, source: null })).toBe("GG Skills: T");
  });
});

describe("stars", () => {
  it("shortens thousands", () => {
    expect([870, 2000, 7591].map(stars)).toEqual(["870", "2k", "7.6k"]);
  });
});

describe("test results", () => {
  const result = (file: string, status: TestStatus, name = "test_x"): TestResult => ({
    name,
    file,
    stage: 0,
    status,
    message: "",
    details: "",
    duration_ms: 1,
  });

  it("reads what a test wanted and got from its message", () => {
    expect(expected("Failed: Expected: johnny\nGot: John, johnny")).toEqual({
      want: "johnny",
      got: "John, johnny",
    });
    expect(expected("AssertionError: assert 1 == 2")).toBeNull();
  });

  it("says a test's name in words", () => {
    expect(testName("test_refunds_once")).toBe("Refunds once");
    expect(testName("refills once")).toBe("Refills once");
    expect(testName("test_")).toBe("test_");
  });

  it("groups by file, failures first", () => {
    const bad = result("tests/test_b.py", "fail");
    expect(
      byFile([result("tests/test_a.py", "pass"), result("tests/test_a.py", "skip"), bad]).map((f) => [
        f.file,
        f.passed,
        f.skipped,
        f.failed,
      ]),
    ).toEqual([
      ["tests/test_b.py", 0, 0, [bad]],
      ["tests/test_a.py", 1, 1, []],
    ]);
  });
});

describe("following a chat", () => {
  class FakeEventSource {
    static last: FakeEventSource;
    closed = false;
    listeners: Record<string, (e: { data: string }) => void> = {};
    constructor(public url: string) {
      FakeEventSource.last = this;
    }
    addEventListener(name: string, fn: (e: { data: string }) => void) {
      this.listeners[name] = fn;
    }
    close() {
      this.closed = true;
    }
    emit(name: string, data: unknown) {
      this.listeners[name]({ data: JSON.stringify(data) });
    }
  }
  beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
  afterEach(() => vi.unstubAllGlobals());

  it("passes on events and statuses until the chat is over", () => {
    const onEvent = vi.fn();
    const onStatus = vi.fn();
    openChatStream("c1", onEvent, onStatus);
    const source = FakeEventSource.last;
    expect(source.url).toBe("/api/rounds/chats/c1/stream");
    const event = { id: 1, turn: 1, kind: "text", payload: {} };
    source.emit("chat", event);
    source.emit("status", { status: "ready" });
    expect(onEvent).toHaveBeenCalledWith(event);
    expect(onStatus).toHaveBeenLastCalledWith("ready");
    expect(source.closed).toBe(false);
    source.emit("status", { status: "void" });
    expect(source.closed).toBe(true);
  });

  it("stops when asked to", () => {
    openChatStream("c1", vi.fn(), vi.fn())();
    expect(FakeEventSource.last.closed).toBe(true);
  });
});
