import {
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link, useOutletContext, useParams } from "react-router";
import type { ShellContext } from "../App";
import { ApiError } from "../api";
import { CodeEditor, type DiffView, type EditorCommand } from "../components/CodeEditor";
import { AgentPanel } from "../components/rounds/AgentPanel";
import { CompanyLogo } from "../components/rounds/CompanyLogo";
import { FileTree } from "../components/rounds/FileTree";
import { BackIcon, ClockIcon, CloseIcon, PlayIcon, ThemeIcon } from "../components/rounds/icons";
import { Fastest, FollowUp, ProblemPane, Submissions } from "../components/rounds/ProblemPane";
import { ResultCard } from "../components/rounds/ResultCard";
import { TestPanel } from "../components/rounds/TestPanel";
import { SignInCard } from "../components/SignInCard";
import {
  type Change,
  changedFiles,
  clock,
  type Files,
  firstFile,
  getRound,
  getRun,
  getSubmissions,
  type Round,
  type RoundSkill,
  type Run,
  resetRound,
  saveFiles,
  startRun,
} from "../rounds";
import { showTheme, startTheme, type Theme } from "../theme";

type SaveState = "idle" | "saving" | "saved" | "failed" | "local";
/** What the right pane shows. */
type Side = "question" | "ai" | "submissions";
/** What a phone shows, one at a time. */
type Pane = "side" | "code" | "tests";
type Layout = { files: number; side: number; tests: number };

const SAVE_DELAY_MS = 900;
const POLL_MS = 700;
const LAYOUT_KEY = "rounds.layout";
const THEME_KEY = "rounds.theme";
const DEFAULT_LAYOUT: Layout = { files: 228, side: 380, tests: 200 };
const skillKey = (slug: string) => `rounds.skill.${slug}`;
const localKey = (slug: string) => `rounds.files.${slug}`;

function readLocal<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}
function writeLocal(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {}
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = isMac ? "⌘" : "Ctrl";

/** The time left of what the company gives, or how long it has been when there's no limit. */
function Clock({
  startedAt,
  solvedAt,
  minutes,
}: {
  startedAt: string | null;
  solvedAt: string | null;
  minutes: number | undefined;
}) {
  const [now, setNow] = useState(Date.now());
  const start = startedAt ? new Date(startedAt).getTime() : null;
  const end = solvedAt ? new Date(solvedAt).getTime() : null;
  const done = start !== null && end !== null && end >= start;
  useEffect(() => {
    if (start === null || done) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [start, done]);
  const used = start === null ? 0 : Math.floor(((done ? end : Math.max(now, start)) - start) / 1000);
  const limit = minutes ? minutes * 60 : null;
  let text = clock(used);
  if (!done && limit !== null)
    text = used <= limit ? `${clock(limit - used)} left` : `${clock(used - limit)} over`;
  return (
    <span
      className={done ? "ide-clock solved" : "ide-clock"}
      title={start === null ? "Starts at your first change" : undefined}
    >
      <ClockIcon />
      <span>
        {done && <span className="ide-clock-word">Solved in </span>}
        {text}
      </span>
    </span>
  );
}

/** A drag handle between two panes; `onDrag` gets how far the pointer has moved since the drag began. */
function Splitter({
  axis,
  label,
  onDrag,
  onEnd,
}: {
  axis: "x" | "y";
  label: string;
  onDrag: (delta: number) => void;
  onEnd: () => void;
}) {
  const begin = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const from = axis === "x" ? e.clientX : e.clientY;
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    document.body.classList.add(axis === "x" ? "dragging-x" : "dragging-y");
    const move = (ev: PointerEvent) => onDrag((axis === "x" ? ev.clientX : ev.clientY) - from);
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      document.body.classList.remove("dragging-x", "dragging-y");
      onEnd();
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  };
  return (
    // biome-ignore lint/a11y/useSemanticElements: a pane splitter, not a horizontal rule
    <div
      role="separator"
      aria-orientation={axis === "x" ? "vertical" : "horizontal"}
      aria-label={label}
      className={`ide-split ${axis}`}
      onPointerDown={begin}
    />
  );
}

export function RoundPage() {
  const { slug = "" } = useParams();
  const { me, meReady, refreshMe } = useOutletContext<ShellContext>();
  const signedIn = me !== null;

  const [round, setRound] = useState<Round | null>(null);
  const [loadError, setLoadError] = useState<"missing" | "failed" | null>(null);
  const [files, setFiles] = useState<Files>({});
  const filesRef = useRef<Files>({});
  const [revision, setRevision] = useState(0);
  const [tabs, setTabs] = useState<string[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [save, setSave] = useState<SaveState>("idle");
  const dirty = useRef(false);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const [run, setRun] = useState<Run | null>(null);
  const [pending, setPending] = useState<{ kind: Run["kind"]; since: number } | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const polling = useRef<string | null>(null);

  const [agentBusy, setAgentBusy] = useState(false);
  const busyRef = useRef(false);
  const [diff, setDiff] = useState<(DiffView & { change: Change }) | null>(null);

  const [side, setSide] = useState<Side>("question");
  const [subs, setSubs] = useState<Run[] | null>(null);
  const [subsFailed, setSubsFailed] = useState(false);
  const [openSub, setOpenSub] = useState<string | null>(null);
  const [part, setPart] = useState(1);
  const [asking, setAsking] = useState<null | "signin" | "reset">(null);
  const [solvedNow, setSolvedNow] = useState<number | null>(null);
  const [pane, setPane] = useState<Pane>("side");
  const [testsOpen, setTestsOpen] = useState(false);
  const [cursor, setCursor] = useState({ line: 1, column: 1 });
  const [layout, setLayout] = useState<Layout>(() => ({
    ...DEFAULT_LAYOUT,
    ...readLocal<Layout>(LAYOUT_KEY),
  }));
  const [theme, setTheme] = useState<Theme>(() => readLocal<Theme>(THEME_KEY) ?? "dark");
  // what the visitor picked for this round; until they do, the first skill picked for the part they're on
  const [ownSkill, setOwnSkill] = useState<{ skill: RoundSkill | null } | null>(null);
  const dragStart = useRef<Layout>(layout);

  const attempt = round?.attempt ?? null;
  const problem = round?.problem ?? null;
  const unlocked = attempt?.unlocked ?? 1;
  const solved = attempt?.solved_at != null;
  const paths = useMemo(() => Object.keys(files).sort(), [files]);
  const pathKey = paths.join("\n");
  // biome-ignore lint/correctness/useExhaustiveDependencies: only the set of paths matters, not their text
  const stablePaths = useMemo(() => paths, [pathKey]);

  // the files that differ from the ones the round began with
  const start = problem?.files;
  const changed = useMemo(
    () => new Set(start ? paths.filter((path) => files[path] !== start[path]) : []),
    [files, paths, start],
  );

  useEffect(() => {
    busyRef.current = agentBusy;
  }, [agentBusy]);

  // the workspace has a theme of its own; leaving puts the site's back
  useEffect(() => showTheme(theme), [theme]);
  useEffect(() => startTheme, []);

  const applyFiles = useCallback((next: Files, fresh: boolean) => {
    filesRef.current = next;
    setFiles(next);
    setRevision((r) => r + 1);
    if (fresh) {
      const first = firstFile(next);
      setTabs(first ? [first] : []);
      setActive(first);
    } else {
      setTabs((ts) => ts.filter((t) => t in next));
      setActive((a) => (a && a in next ? a : firstFile(next)));
    }
  }, []);

  // ---- saving ----

  const flush = useCallback(async (): Promise<boolean> => {
    clearTimeout(saveTimer.current);
    if (!dirty.current) return true;
    if (!signedIn) {
      writeLocal(localKey(slug), filesRef.current);
      dirty.current = false;
      setSave("local");
      return true;
    }
    if (busyRef.current) return false;
    dirty.current = false;
    setSave("saving");
    try {
      const saved = await saveFiles(slug, filesRef.current);
      setSave("saved");
      setRound((r) => (r ? { ...r, attempt: { ...saved, files: filesRef.current } } : r));
      writeLocal(localKey(slug), null);
      return true;
    } catch {
      dirty.current = true;
      setSave("failed");
      return false;
    }
  }, [signedIn, slug]);

  const touched = useCallback(() => {
    dirty.current = true;
    setSave((s) => (s === "failed" ? s : "idle"));
    clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => void flush(), SAVE_DELAY_MS);
  }, [flush]);

  useEffect(() => {
    const leaving = (e: BeforeUnloadEvent) => {
      if (!dirty.current) return;
      if (!signedIn) writeLocal(localKey(slug), filesRef.current);
      else e.preventDefault();
    };
    window.addEventListener("beforeunload", leaving);
    return () => window.removeEventListener("beforeunload", leaving);
  }, [signedIn, slug]);

  // ---- loading ----

  const loadSubs = useCallback(() => {
    setSubsFailed(false);
    getSubmissions(slug)
      .then((r) => setSubs(r.submissions))
      .catch(() => setSubsFailed(true));
  }, [slug]);

  const poll = useCallback((id: string) => {
    polling.current = id;
    const tick = async () => {
      if (polling.current !== id) return;
      try {
        const r = await getRun(id);
        if (polling.current !== id) return;
        if (r.status === "done" || r.status === "error") {
          polling.current = null;
          setPending(null);
          setRun(r);
          return r;
        }
      } catch {
        // a missed poll is retried
      }
      await new Promise((res) => setTimeout(res, POLL_MS));
      return tick();
    };
    return tick();
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: loads once per round and sign-in
  useEffect(() => {
    if (!meReady) return;
    let live = true;
    setRound(null);
    setLoadError(null);
    setRun(null);
    setSubs(null);
    setDiff(null);
    setSide("question");
    setTestsOpen(false);
    setOwnSkill(readLocal(skillKey(slug)));
    getRound(slug)
      .then((r) => {
        if (!live) return;
        const local = r.attempt ? null : readLocal<Files>(localKey(slug));
        setRound(r);
        setPart(r.attempt?.solved_at ? 1 : (r.attempt?.unlocked ?? 1));
        applyFiles(r.attempt?.files ?? local ?? r.problem.files, true);
        setRun(r.last_run);
        if (r.last_run?.kind === "submit" && !r.attempt?.solved_at) setTestsOpen(true);
        if (r.attempt) loadSubs();
        if (r.last_run && (r.last_run.status === "queued" || r.last_run.status === "running")) {
          setPending({ kind: r.last_run.kind, since: Date.now() });
          void poll(r.last_run.id);
        }
        dirty.current = false;
        setSave(signedIn ? (r.attempt ? "saved" : "idle") : local ? "local" : "idle");
        // what was typed before signing in becomes the working copy
        if (signedIn && local) touched();
      })
      .catch((e) => {
        if (live) setLoadError(e instanceof ApiError && e.status === 404 ? "missing" : "failed");
      });
    return () => {
      live = false;
      polling.current = null;
      clearTimeout(saveTimer.current);
    };
  }, [slug, meReady, signedIn]);

  const refreshRound = useCallback(async () => {
    const r = await getRound(slug);
    setRound((old) => (old ? { ...r, chats: old.chats } : r));
    return r;
  }, [slug]);

  // asking the AI starts the clock, like the first change does
  const started = round?.attempt != null;
  useEffect(() => {
    if (agentBusy && !started) void refreshRound().catch(() => undefined);
  }, [agentBusy, started, refreshRound]);

  // ---- running ----

  const go = useCallback(
    async (kind: Run["kind"]) => {
      if (!signedIn) {
        setAsking("signin");
        return;
      }
      if (pending || busyRef.current) return;
      clearTimeout(saveTimer.current);
      setRunError(null);
      setPending({ kind, since: Date.now() });
      setPane("tests");
      setTestsOpen(true);
      setOpenSub(null);
      const wasSolved = round?.attempt?.solved_at != null;
      try {
        const created = await startRun(slug, kind, filesRef.current);
        dirty.current = false;
        setSave("saved");
        setRun(created);
        const done = await poll(created.id);
        if (!done) return;
        // the first run starts the clock, and a submit can open the next part
        const r = await refreshRound();
        if (kind === "submit") {
          loadSubs();
          if (done.passed) {
            setSide("question");
            if (r.attempt?.solved_at && !wasSolved && r.attempt.started_at) {
              setSolvedNow(
                (new Date(r.attempt.solved_at).getTime() - new Date(r.attempt.started_at).getTime()) / 1000,
              );
            }
          }
        }
      } catch (e) {
        setPending(null);
        const code = e instanceof ApiError ? e.code : undefined;
        if (code === "login_required") setAsking("signin");
        else if (code === "run_in_progress")
          setRunError("Your last run is still going. Wait for it to finish.");
        else if (code === "too_large" || code === "too_many_files")
          setRunError("The files are too big to run.");
        else setRunError("Couldn't start the tests. Try again.");
      }
    },
    [signedIn, pending, round, slug, poll, refreshRound, loadSubs],
  );

  const onCommand = useCallback(
    (command: EditorCommand) => {
      if (command === "save") void flush();
      else void go(command);
    },
    [flush, go],
  );

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || !(e.metaKey || e.ctrlKey)) return;
      if (e.key === "s") {
        e.preventDefault();
        void flush();
      } else if (e.key === "'") {
        e.preventDefault();
        void go("run");
      } else if (e.key === "Enter") {
        e.preventDefault();
        void go("submit");
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [flush, go]);

  // ---- files ----

  const onEdit = useCallback(
    (path: string, text: string) => {
      filesRef.current = { ...filesRef.current, [path]: text };
      setFiles(filesRef.current);
      touched();
    },
    [touched],
  );

  const open = useCallback((path: string) => {
    setDiff(null);
    setTabs((ts) => (ts.includes(path) ? ts : [...ts, path]));
    setActive(path);
    setPane("code");
  }, []);

  const close = (path: string) => {
    setTabs((ts) => {
      const i = ts.indexOf(path);
      const next = ts.filter((t) => t !== path);
      if (active === path) setActive(next[Math.min(i, next.length - 1)] ?? null);
      return next;
    });
  };

  const create = (path: string) => {
    applyFiles({ ...filesRef.current, [path]: "" }, false);
    open(path);
    touched();
  };

  const remove = (path: string) => {
    const next = { ...filesRef.current };
    delete next[path];
    applyFiles(next, false);
    touched();
  };

  const onTurnEnd = useCallback(
    async (before: Files): Promise<Change[]> => {
      const r = await refreshRound();
      const after = r.attempt?.files ?? filesRef.current;
      const changes = changedFiles(before, after);
      applyFiles(after, false);
      dirty.current = false;
      setSave("saved");
      return changes;
    },
    [refreshRound, applyFiles],
  );

  const onBusy = useCallback((b: boolean) => {
    busyRef.current = b;
    setAgentBusy(b);
  }, []);

  const getFiles = useCallback(() => filesRef.current, []);

  const showChange = useCallback((change: Change) => {
    setDiff({ path: change.path, before: change.before ?? "", after: change.after ?? "", change });
    setPane("code");
  }, []);

  const revert = () => {
    if (!diff) return;
    const next = { ...filesRef.current };
    if (diff.change.before === null) delete next[diff.path];
    else next[diff.path] = diff.change.before;
    applyFiles(next, false);
    setDiff(null);
    touched();
  };

  const startOver = async () => {
    setAsking(null);
    if (!problem) return;
    if (!signedIn) {
      writeLocal(localKey(slug), null);
      dirty.current = false;
      applyFiles(problem.files, true);
      setPart(1);
      setSave("idle");
      return;
    }
    clearTimeout(saveTimer.current);
    try {
      const a = await resetRound(slug);
      dirty.current = false;
      setRound((r) => (r ? { ...r, attempt: a } : r));
      applyFiles(a.files, true);
      setPart(1);
      setRun(null);
      setDiff(null);
      setTestsOpen(false);
      setSave("saved");
      void refreshRound();
    } catch (e) {
      setRunError(
        e instanceof ApiError && e.code === "agent_busy"
          ? "Wait for the AI to finish before starting over."
          : "Couldn't start over. Try again.",
      );
    }
  };

  const openSubmission = (id: string) => {
    setOpenSub(id);
    setPane("tests");
    setTestsOpen(true);
    getRun(id)
      .then(setRun)
      .catch(() => setRunError("Couldn't load that submission."));
  };

  // ---- layout ----

  const resize = (patch: (start: Layout, d: number) => Partial<Layout>) => (d: number) =>
    setLayout({ ...dragStart.current, ...patch(dragStart.current, d) });
  const settle = () =>
    setLayout((l) => {
      dragStart.current = l;
      writeLocal(LAYOUT_KEY, l);
      return l;
    });
  const chooseSkill = useCallback(
    (skill: RoundSkill | null) => {
      setOwnSkill({ skill });
      writeLocal(skillKey(slug), { skill });
    },
    [slug],
  );
  const showSide = (next: Side) => {
    setSide(next);
    setPane("side");
  };
  const flipTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    writeLocal(THEME_KEY, next);
  };
  const onCursor = useCallback((line: number, column: number) => setCursor({ line, column }), []);

  // ---- render ----

  if (loadError === "missing")
    return (
      <div className="round-missing">
        <h1>No round here</h1>
        <p>
          It may have been taken down. <Link to="/rounds">See all rounds</Link>
        </p>
      </div>
    );
  if (loadError === "failed")
    return (
      <div className="round-missing">
        <p className="error" role="alert">
          Couldn't load this round. Reload to try again.
        </p>
      </div>
    );

  const last = problem?.stages.at(-1);
  const running = pending !== null || run?.status === "queued" || run?.status === "running";
  const blockReason = agentBusy ? "Wait for the AI to finish" : running ? "Tests are running" : undefined;
  const skill = ownSkill ? ownSkill.skill : (round?.skills[0] ?? null);
  const company = problem?.interview?.company;
  const tests = testsOpen ? `${layout.tests}px` : "42px";
  const grid = {
    "--w-files": `${layout.files}px`,
    "--w-side": `${layout.side}px`,
    "--h-tests": tests,
  } as React.CSSProperties;

  return (
    <div className="round-ide" data-pane={pane} style={grid}>
      <header className="ide-bar">
        <Link to="/rounds" className="ide-icon" aria-label="All rounds">
          <BackIcon />
        </Link>
        {company && <CompanyLogo company={company} />}
        <h1>{problem?.title}</h1>
        {save === "failed" && (
          <button type="button" className="ide-unsaved" onClick={() => void flush()}>
            Not saved. Try again
          </button>
        )}
        {save === "local" && <span className="ide-local">Saved in this browser</span>}
        <Clock
          startedAt={attempt?.started_at ?? null}
          solvedAt={attempt?.solved_at ?? null}
          minutes={problem?.interview?.minutes}
        />
        <button
          type="button"
          className="ide-icon ide-theme"
          onClick={flipTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"}`}
          title={`Switch to ${theme === "dark" ? "light" : "dark"}`}
        >
          <ThemeIcon />
        </button>
        <button
          type="button"
          className="ide-btn"
          onClick={() => void go("run")}
          disabled={!problem || running || agentBusy}
          title={blockReason ?? `Run the repo's own tests (${MOD} ')`}
        >
          <PlayIcon />
          Run<span className="ide-wide"> tests</span>
        </button>
        <button
          type="button"
          className="ide-btn submit"
          onClick={() => void go("submit")}
          disabled={!problem || running || agentBusy}
          title={blockReason ?? `Run the hidden tests too (${MOD} ↵)`}
        >
          Submit
        </button>
      </header>

      <nav className="ide-panes" aria-label="Panels">
        {(
          [
            ["Question", pane === "side" && side !== "ai", () => showSide("question")],
            ["Code", pane === "code", () => setPane("code")],
            [
              "Tests",
              pane === "tests",
              () => {
                setPane("tests");
                setTestsOpen(true);
              },
            ],
            ["AI", pane === "side" && side === "ai", () => showSide("ai")],
          ] as const
        ).map(([label, on, show]) => (
          <button key={label} type="button" aria-pressed={on} onClick={show}>
            {label}
          </button>
        ))}
      </nav>

      <FileTree
        name={problem?.source?.url.split("/").pop() ?? "Files"}
        files={files}
        active={diff ? null : active}
        changed={changed}
        readOnly={agentBusy}
        onOpen={open}
        onCreate={create}
        onDelete={remove}
      />
      <Splitter
        axis="x"
        label="Resize the files"
        onDrag={resize((s, d) => ({ files: Math.min(420, Math.max(160, s.files + d)) }))}
        onEnd={settle}
      />

      <main className="ide-mid">
        <div className="ide-code">
          <div className="ide-filetabs" role="tablist" aria-label="Open files">
            {tabs.map((t) => (
              <div key={t} className={t === active && !diff ? "ide-filetab active" : "ide-filetab"}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={t === active && !diff}
                  title={t}
                  onClick={() => open(t)}
                >
                  {t.split("/").pop()}
                  {changed.has(t) && (
                    <span className="ft-changed" title="Changed">
                      <span className="sr-only">, changed</span>
                    </span>
                  )}
                </button>
                <button type="button" className="ide-x" aria-label={`Close ${t}`} onClick={() => close(t)}>
                  <CloseIcon />
                </button>
              </div>
            ))}
          </div>
          {diff ? (
            <div className="ide-path">
              <span>What the AI changed in {diff.path.split("/").join(" / ")}</span>
              <span className="ide-path-actions">
                <button type="button" onClick={revert} disabled={agentBusy}>
                  Undo this change
                </button>
                <button type="button" onClick={() => setDiff(null)}>
                  Close
                </button>
              </span>
            </div>
          ) : (
            active && (
              <div className="ide-path">
                <span>{active.split("/").join(" / ")}</span>
                <span>
                  {agentBusy
                    ? "Read-only while the AI works"
                    : `Line ${cursor.line}, column ${cursor.column}`}
                </span>
              </div>
            )
          )}
          <CodeEditor
            scope={slug}
            files={files}
            revision={revision}
            active={active}
            readOnly={agentBusy}
            theme={theme}
            diff={diff}
            onChange={onEdit}
            onCommand={onCommand}
            onCursor={onCursor}
          />
        </div>
        {testsOpen && (
          <Splitter
            axis="y"
            label="Resize the tests"
            onDrag={resize((s, d) => ({ tests: Math.min(640, Math.max(100, s.tests - d)) }))}
            onEnd={settle}
          />
        )}
        <TestPanel
          run={run}
          pending={pending}
          error={runError}
          solvedIn={
            attempt?.solved_at && attempt.started_at
              ? (new Date(attempt.solved_at).getTime() - new Date(attempt.started_at).getTime()) / 1000
              : null
          }
          source={problem?.source ?? null}
          open={testsOpen}
          onOpen={setTestsOpen}
        />
      </main>

      <Splitter
        axis="x"
        label="Resize the question"
        onDrag={resize((s, d) => ({ side: Math.min(720, Math.max(300, s.side - d)) }))}
        onEnd={settle}
      />
      <aside className="ide-side" aria-label="Question and AI">
        <div className="ide-tabs" role="tablist">
          {(
            [
              ["question", "Question"],
              ["ai", "AI"],
              ...(subs?.length || side === "submissions" ? [["submissions", "Submissions"]] : []),
            ] as [Side, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={side === id}
              onClick={() => showSide(id)}
            >
              {label}
            </button>
          ))}
        </div>
        {side !== "ai" && (
          <div className="ide-side-body" role="tabpanel">
            {!round && <div className="rp-skeleton" aria-hidden="true" />}
            {round && problem && side === "question" && (
              <ProblemPane
                problem={problem}
                unlocked={unlocked}
                solved={solved}
                part={part}
                onPart={setPart}
                onStartOver={() => setAsking("reset")}
              />
            )}
            {round && side === "submissions" && (
              <>
                <Submissions runs={subs} failed={subsFailed} onOpen={openSubmission} openId={openSub} />
                <Fastest solves={round.fastest} />
              </>
            )}
          </div>
        )}
        {round && (
          <div className="ide-ai" role="tabpanel" hidden={side !== "ai"}>
            <AgentPanel
              key={`${slug}-${signedIn}`}
              slug={slug}
              me={me}
              shown={side === "ai"}
              chats={round.chats}
              part={problem && problem.stages.length > 1 ? unlocked : null}
              skill={skill}
              picked={round.skills}
              onSkill={chooseSkill}
              paths={stablePaths}
              getFiles={getFiles}
              onBusy={onBusy}
              onTurnEnd={onTurnEnd}
              onOpenChange={showChange}
              onOpenFile={open}
              onSignIn={() => setAsking("signin")}
              refreshMe={refreshMe}
            />
          </div>
        )}
      </aside>

      {asking === "signin" && (
        // biome-ignore lint/a11y/noStaticElementInteractions: the backdrop closes the dialog; Escape does too
        <div
          className="scrim"
          onClick={(e) => e.target === e.currentTarget && setAsking(null)}
          onKeyDown={(e) => e.key === "Escape" && setAsking(null)}
        >
          <div className="dialog round-signin" role="dialog" aria-modal="true" aria-label="Sign in">
            <SignInCard
              title="Sign in to run your code"
              why="Your files stay in this browser while you sign in."
              onChange={() => setAsking(null)}
            />
          </div>
        </div>
      )}
      {asking === "reset" && (
        // biome-ignore lint/a11y/noStaticElementInteractions: the backdrop closes the dialog; Escape does too
        <div
          className="scrim"
          onClick={(e) => e.target === e.currentTarget && setAsking(null)}
          onKeyDown={(e) => e.key === "Escape" && setAsking(null)}
        >
          <div className="dialog" role="alertdialog" aria-modal="true" aria-labelledby="reset-title">
            <h2 id="reset-title">Start over?</h2>
            <p>
              Your files go back to how the round began
              {problem && problem.stages.length > 1 ? " and only Part 1 stays open" : ""}.
              {solved ? " Your solve and its time stay." : " The clock starts again."}
            </p>
            <div className="dialog-actions">
              <button type="button" className="btn-outlined" onClick={() => setAsking(null)}>
                Keep working
              </button>
              <button type="button" className="btn-primary" onClick={() => void startOver()}>
                Start over
              </button>
            </div>
          </div>
        </div>
      )}
      {solvedNow !== null && problem && (
        // biome-ignore lint/a11y/noStaticElementInteractions: the backdrop closes the card
        <div
          className="scrim solved-scrim"
          onClick={(e) => e.target === e.currentTarget && setSolvedNow(null)}
          onKeyDown={(e) => e.key === "Escape" && setSolvedNow(null)}
        >
          <div className="dialog solved-card" role="dialog" aria-modal="true" aria-labelledby="solved-title">
            <div className="solved-burst" aria-hidden="true">
              {Array.from({ length: 14 }, (_, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: decoration
                <span key={i} style={{ "--i": i } as React.CSSProperties} />
              ))}
            </div>
            <h2 id="solved-title">Solved</h2>
            <p className="solved-time">{clock(solvedNow)}</p>
            <ResultCard problem={problem} />
            {last?.question && last.answer && <FollowUp question={last.question} answer={last.answer} />}
            <div className="dialog-actions">
              <button type="button" className="btn-outlined" onClick={() => setSolvedNow(null)}>
                Keep looking
              </button>
              <Link to="/rounds" className="btn-primary">
                More rounds
              </Link>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
