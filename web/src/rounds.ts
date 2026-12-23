/** Repo rounds: the API, and the pure helpers the workspace uses. */

import { ApiError } from "./api";

export type Difficulty = "easy" | "medium" | "hard";
export type Language = "python" | "typescript";
export type Files = Record<string, string>;

/** The interview a round is practice for. */
export type Interview = {
  company: string;
  /** What the company calls it, like "AI coding round". */
  round: string;
  /** How long the company gives for it. */
  minutes: number;
  /** How many candidates say they were asked this very question, and where. */
  reports?: number;
  url?: string;
};

/** The open-source project a round's code is from. */
export type Source = {
  name: string;
  url: string;
  about?: string;
  license: string;
  stars?: number;
  /** How the project fixed it; sent once the round is solved. */
  fix?: string;
};

export type ProblemSummary = {
  slug: string;
  number: number;
  title: string;
  difficulty: Difficulty;
  language: Language;
  summary: string;
  interview: Interview | null;
  source: Source | null;
  /** The visitor's own progress, when signed in: whether they've started, and how long their solve took. */
  started: boolean;
  seconds: number | null;
};

export type Stage = {
  title: string;
  /** Null until the part before it passes. */
  body: string | null;
  /** What the interviewer asks about it, and a strong answer; null until it passes, or when there is none. */
  question: string | null;
  answer: string | null;
};

export type Problem = {
  slug: string;
  number: number;
  title: string;
  difficulty: Difficulty;
  language: Language;
  summary: string;
  statement: string;
  interview: Interview | null;
  source: Source | null;
  stages: Stage[];
  /** The starting repository. */
  files: Files;
};

export type Attempt = {
  files: Files;
  unlocked: number;
  started_at: string;
  updated_at: string;
  solved_at: string | null;
  agent_busy: boolean;
};

export type TestStatus = "pass" | "fail" | "error" | "skip";
export type TestResult = {
  name: string;
  file: string;
  stage: number;
  status: TestStatus;
  message: string;
  details: string;
  duration_ms: number;
};
export type StageResult = { stage: number; title: string; passed: number; total: number };
export type Agent = { harness: string; model: string; skill: string | null };

export type Run = {
  id: string;
  kind: "run" | "submit";
  status: "queued" | "running" | "done" | "error";
  passed: boolean | null;
  stages_graded: number;
  stages_total: number | null;
  tests: TestResult[];
  stages: StageResult[];
  error: string | null;
  duration_ms: number | null;
  output: string;
  assist: { agents?: Agent[] };
  created_at: string | null;
  finished_at: string | null;
};

/** Who helped with a solve. */
export type Help = { agent: boolean; skills: string[] };
export type Solve = Help & { name: string; seconds: number };
/** A skill to give the round's agent. */
export type RoundSkill = { id: string; name: string; description?: string | null; source_url?: string };

export type AgentChat = { id: string; status: string; harness: string; model: string };

export type ChatEvent = { id: number; turn: number; kind: string; payload: Record<string, unknown> };
/** running: a turn is under way; ready: the last one is done; void: it was cut short. */
export type ChatStatus = "running" | "ready" | "void";
/** A chat with the round's AI. */
export type Chat = {
  id: string;
  status: ChatStatus;
  /** What it runs on, like "Claude Code", and the model. */
  agent: string;
  model: string;
  skill: string | null;
  turn: number;
  /** What the visitor sent, one per turn. */
  messages: { turn: number; text: string }[];
  events: ChatEvent[];
  failure_reason: string | null;
};

export type Round = {
  problem: Problem;
  attempt: Attempt | null;
  chats: AgentChat[];
  last_run: Run | null;
  fastest: Solve[];
  /** Picked for the part the visitor is on. */
  skills: RoundSkill[];
};

/** How a round went. */
export type Result = Help & {
  seconds: number | null;
  parts: { title: string; tries: boolean[]; seconds: number | null }[];
};

async function call<T>(path: string, method = "GET", data?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers,
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const text = await res.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : undefined;
  } catch {
    body = text;
  }
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

const at = (slug: string) => `/api/rounds/${encodeURIComponent(slug)}`;

export const getRounds = () => call<{ problems: ProblemSummary[] }>("/api/rounds");
export const getRound = (slug: string) => call<Round>(at(slug));
export const startRound = (slug: string) => call<Attempt>(`${at(slug)}/start`, "POST");
/** Saves the working copy; the first save makes it and starts the round's clock. */
export const saveFiles = (slug: string, files: Files) =>
  call<Omit<Attempt, "files">>(`${at(slug)}/files`, "PUT", { files });
export const resetRound = (slug: string) => call<Attempt>(`${at(slug)}/reset`, "POST");
export const startRun = (slug: string, kind: Run["kind"], files: Files) =>
  call<Run>(`${at(slug)}/runs`, "POST", { kind, files });
export const getRun = (id: string) => call<Run>(`/api/rounds/runs/${encodeURIComponent(id)}`);
export const getSubmissions = (slug: string) => call<{ submissions: Run[] }>(`${at(slug)}/submissions`);
export const getResult = (slug: string) => call<Result>(`${at(slug)}/result`);
export type AgentMessage = {
  text: string;
  harness: string;
  model: { id: string; label: string };
  skill_id: string | null;
  files: Files;
};
export const askAgent = (slug: string, message: AgentMessage) =>
  call<{ chat_id: string; turn: number }>(`${at(slug)}/agent`, "POST", message);

/** Where a chat with the AI is, and the steps of its turns (local.ts runs them). */
export const chatPath = (id: string, step?: "stream" | "stop" | "claim" | "lines" | "done") =>
  `/api/rounds/chats/${encodeURIComponent(id)}${step ? `/${step}` : ""}`;
export const getChat = (id: string) => call<Chat>(chatPath(id));
export const stopChat = (id: string) => call<{ status: ChatStatus }>(chatPath(id, "stop"), "POST");

/** Follows a chat live. Returns a function that closes the stream. */
export function openChatStream(
  id: string,
  onEvent: (e: ChatEvent) => void,
  onStatus: (status: ChatStatus) => void,
): () => void {
  const source = new EventSource(chatPath(id, "stream"));
  source.addEventListener("chat", (e) => onEvent(JSON.parse(e.data) as ChatEvent));
  source.addEventListener("status", (e) => {
    const { status } = JSON.parse(e.data) as { status: ChatStatus };
    onStatus(status);
    // the server ends the stream there; this stops the browser from opening it again
    if (status === "void") source.close();
  });
  return () => source.close();
}

// ---- pure helpers ----

export type TreeNode = { name: string; path: string; children?: TreeNode[] };

/** The file paths as a tree: folders first, each level sorted by name. */
export function buildTree(paths: string[]): TreeNode[] {
  type Dir = { dirs: Map<string, Dir>; files: string[] };
  const root: Dir = { dirs: new Map(), files: [] };
  for (const path of paths) {
    const parts = path.split("/");
    let dir = root;
    for (const part of parts.slice(0, -1)) {
      let next = dir.dirs.get(part);
      if (!next) {
        next = { dirs: new Map(), files: [] };
        dir.dirs.set(part, next);
      }
      dir = next;
    }
    dir.files.push(path);
  }
  const walk = (dir: Dir, prefix: string): TreeNode[] => [
    ...[...dir.dirs.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([name, sub]) => ({
        name,
        path: prefix + name,
        children: walk(sub, `${prefix}${name}/`),
      })),
    ...dir.files
      .map((path) => ({ name: path.slice(prefix.length), path }))
      .sort((a, b) => a.name.localeCompare(b.name)),
  ];
  return walk(root, "");
}

const isTest = (path: string) => /(^|\/)tests?\//.test(path) || /(^|\/)test_|\.test\./.test(path);
const CODE = /\.(py|ts|tsx|js|jsx|mjs|mts)$/;

/** The file a round opens on: its README if the editor can show it well, else the first file of real code. */
export function firstFile(files: Files): string | null {
  const paths = Object.keys(files).sort();
  return (
    paths.find((p) => p.toLowerCase() === "readme.md") ??
    paths.find((p) => CODE.test(p) && !isTest(p) && !p.endsWith("__init__.py")) ??
    paths[0] ??
    null
  );
}

const LANGUAGES: Record<string, string> = {
  py: "python",
  ts: "typescript",
  tsx: "typescript",
  mts: "typescript",
  js: "javascript",
  mjs: "javascript",
  jsx: "javascript",
  json: "json",
  md: "markdown",
  yaml: "yaml",
  yml: "yaml",
  toml: "ini",
  ini: "ini",
  cfg: "ini",
  sh: "shell",
  css: "css",
  html: "html",
  sql: "sql",
};

/** The editor language for a file, from its extension. */
export function languageOf(path: string): string {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return name === "Dockerfile" ? "dockerfile" : "plaintext";
  return LANGUAGES[name.slice(dot + 1).toLowerCase()] ?? "plaintext";
}

export type Change = { path: string; before: string | null; after: string | null };

/** What changed between two sets of files, in path order. */
export function changedFiles(before: Files, after: Files): Change[] {
  const paths = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
  return paths
    .filter((p) => before[p] !== after[p])
    .map((p) => ({ path: p, before: before[p] ?? null, after: after[p] ?? null }));
}

/** Lines added and removed, roughly: what a diff summary shows. */
export function lineDelta(before: string | null, after: string | null): { added: number; removed: number } {
  const a = before === null ? [] : before.split("\n");
  const b = after === null ? [] : after.split("\n");
  const count = (lines: string[]) => {
    const m = new Map<string, number>();
    for (const l of lines) m.set(l, (m.get(l) ?? 0) + 1);
    return m;
  };
  const ca = count(a);
  const cb = count(b);
  let removed = 0;
  let added = 0;
  for (const [line, n] of ca) removed += Math.max(0, n - (cb.get(line) ?? 0));
  for (const [line, n] of cb) added += Math.max(0, n - (ca.get(line) ?? 0));
  return { added, removed };
}

/** A duration as the round's clock shows it: m:ss, or h:mm:ss past an hour. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** Who helped, in words: "with tdd", "with an agent", "on their own". */
export function helped(h: Help, whose = "your"): string {
  if (h.skills.length > 0) return `with ${h.skills.join(" and ")}`;
  return h.agent ? "with an agent" : `on ${whose} own`;
}

/** A star count as GitHub shows it: "7.6k". */
export const stars = (n: number) => (n < 1000 ? String(n) : `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`);

/** Where a round comes from, in a line for the list. */
export function origin(p: Pick<ProblemSummary, "interview" | "source" | "summary">): string {
  const { interview, source } = p;
  if (source) {
    const repo = source.stars ? `${source.name} (${stars(source.stars)} stars on GitHub)` : source.name;
    return interview
      ? `${interview.company} ${interview.round.toLowerCase()} practice, in ${repo}`
      : `In ${repo}`;
  }
  if (interview?.reports)
    return interview.reports === 1
      ? "1 candidate reported it"
      : `${interview.reports} candidates reported it`;
  return p.summary;
}

/** A round's result to paste anywhere: a square per submission, nothing about the answer. */
export function shareText(
  problem: Pick<Problem, "slug" | "title" | "interview" | "source">,
  r: Result,
  origin: string,
) {
  const tries = r.parts
    .map((p) => p.tries.map((ok) => (ok ? "🟩" : "🟥")).join(""))
    .filter(Boolean)
    .join(" ");
  const { interview, source } = problem;
  const from = source
    ? `, a bug in ${source.name}`
    : interview?.reports
      ? `, asked at ${interview.company}`
      : "";
  return [
    `GG Skills: ${problem.title}${from}`,
    ...(r.seconds !== null ? [`Solved in ${clock(r.seconds)} ${helped(r, "my")}`] : []),
    tries,
    `${origin}/rounds/${problem.slug}`,
  ].join("\n");
}

/** What a failed test wanted and what it got, when its message says so on lines of their own. */
export function expected(message: string): { want: string; got: string } | null {
  const found = message.match(/Expected: ?(.*)\n\s*(?:Got|Received): ?(.*)/);
  return found ? { want: found[1], got: found[2] } : null;
}

/** A test's name as words: "test_matches_with_flags" is "Matches with flags". */
export function testName(name: string): string {
  const words = name
    .replace(/^test_?/, "")
    .replaceAll("_", " ")
    .trim();
  return words ? words[0].toUpperCase() + words.slice(1) : name;
}

export type FileTests = { file: string; passed: number; skipped: number; failed: TestResult[] };

/** Test results by the file they're in, the ones with failures first. */
export function byFile(tests: TestResult[]): FileTests[] {
  const files = new Map<string, FileTests>();
  for (const t of tests) {
    const f = files.get(t.file) ?? { file: t.file, passed: 0, skipped: 0, failed: [] };
    if (t.status === "pass") f.passed++;
    else if (t.status === "skip") f.skipped++;
    else f.failed.push(t);
    files.set(t.file, f);
  }
  return [...files.values()].sort(
    (a, b) => Number(b.failed.length > 0) - Number(a.failed.length > 0) || a.file.localeCompare(b.file),
  );
}

/** Whether a new file's path is one the server will take: relative, plain parts, not already there. */
export function newPathProblem(path: string, existing: Files): string | null {
  const p = path.trim();
  if (!p) return "Type a path, like src/util.py.";
  if (
    p.startsWith("/") ||
    p.includes("\\") ||
    p.split("/").some((part) => part === "" || part === "." || part === "..")
  )
    return "Use a relative path with plain folder names.";
  if (p.length > 200) return "That path is too long.";
  if (p in existing) return "That file already exists.";
  return null;
}

export const DIFFICULTY_LABEL: Record<Difficulty, string> = { easy: "Easy", medium: "Medium", hard: "Hard" };
export const LANGUAGE_LABEL: Record<Language, string> = { python: "Python", typescript: "TypeScript" };
