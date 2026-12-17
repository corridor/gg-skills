import { markSigningIn } from "./draft";

export type Me = {
  /** What the leaderboard calls them; null until they choose, for someone who didn't sign in with GitHub. */
  name: string | null;
  /** Null without a GitHub account. */
  github_login: string | null;
  /** Their first name at Google, while `name` is null. */
  suggested_name?: string;
  is_admin: boolean;
  consented: boolean;
  chatgpt_connected: boolean;
  chatgpt_welcome_pending: boolean;
};

export type Harness = { id: string; label: string; models: string[] };
/** `local_harnesses`: what gg-login can run on the visitor's own computer, on their own subscription. */
export type Options = { harnesses: Harness[]; siwc_enabled: boolean; local_harnesses?: Harness[] };
/** corridor: our key; chatgpt: the visitor's ChatGPT plan; local: their own CLI, on their computer (gg-login). */
export type Billing = "corridor" | "chatgpt" | "local";
/** test: a blind test, two agents and a vote; use: one agent with the skill, no vote, private to its owner. */
export type Mode = "test" | "use";

export type Skill = {
  id: string;
  name: string;
  repo: string;
  license: string | null;
  category: string | null;
  description: string | null;
  example_tasks: string[];
  stars: number;
  source_url: string;
};

export type ChatSummary = { id: string; title: string; created_at: string };

export type ChatEvent = {
  id: number;
  side: "a" | "b";
  turn: number;
  kind: string;
  payload: Record<string, unknown>;
};

export type ChatStatus = "queued" | "running" | "ready" | "voted" | "void" | "auto" | (string & {});
export type Side = "a" | "b";
export type Choice = "a" | "b" | "tie" | "bad";

export type Chat = {
  id: string;
  status: ChatStatus;
  queue_position: number;
  skill: { id: string; name: string; repo: string; source_url: string };
  harness: string;
  harness_label: string;
  model: string;
  billing: Billing;
  mode: Mode;
  task: string;
  /** What the visitor sent after the task, one per later turn. Older servers send none. */
  messages?: { turn: number; text: string }[];
  turn: number;
  max_turns: number;
  is_owner: boolean;
  can_vote: boolean;
  can_follow_up: boolean;
  events: ChatEvent[];
  files: { a: string[]; b: string[] };
  /** Per side, a signed base URL a sandboxed preview frame can load files from without the cookie. */
  preview?: { a: string; b: string };
  failure_side: Side | null;
  failure_reason: string | null;
  vote: Choice | null;
  reveal: { skill_side: Side; skill_loaded: boolean; outcome: string | null } | null;
};

export type StreamStatus = { status: ChatStatus; queue_position: number };
export type ChatFiles = { a: string[]; b: string[] };

export type RankedEntry = {
  name: string;
  repo: string;
  source_url: string;
  rate: number;
  low: number;
  high: number;
  results: number;
  verdict: string;
};
export type ProvisionalEntry = {
  name: string;
  repo: string;
  source_url: string;
  results: number;
  needed: number;
};
export type Leaderboard = { ranked: RankedEntry[]; provisional: ProvisionalEntry[] };

export type NewChat = {
  skill_id: string;
  harness: string;
  model: string;
  task: string;
  billing?: Billing;
  mode?: Mode;
};

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown) {
    super(`API error ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }

  /** The API's machine-readable error code, e.g. "consent_required". */
  get code(): string | undefined {
    const b = this.body;
    return typeof b === "object" && b !== null && "error" in b && typeof b.error === "string"
      ? b.error
      : undefined;
  }

  /** The moderation reason, when this is a 422 moderation error. */
  get reason(): string | undefined {
    const b = this.body;
    return typeof b === "object" && b !== null && "reason" in b && typeof b.reason === "string"
      ? b.reason
      : undefined;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init?.body) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { credentials: "same-origin", ...init, headers });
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

const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });

export type Spend = {
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  cost_usd: number;
};
/** Visitors see only the share of today's limit they've used; admins have no limit and see tokens and cost. */
export type Usage =
  | { limited: true; used: number; resets_at: string }
  | {
      limited: false;
      resets_at: string;
      today: Spend;
      this_month: Spend;
      all_time: Spend;
      by_model: (Spend & { model: string })[];
    };
/** What the whole site has cost Corridor; admins only. */
export type AdminSpend = {
  ceiling_usd: number;
  resets_at: string;
  today: Spend;
  this_month: Spend;
  all_time: Spend;
  by_model: (Spend & { model: string })[];
  top_users: (Spend & { name: string; chats: number })[];
  finder: { today: Spend; this_month: Spend; all_time: Spend };
};

export const getMe = () => request<Me>("/api/me");
export const getUsage = () => request<Usage>("/api/me/usage");
export const getAdminSpend = () => request<AdminSpend>("/api/admin/spend");
/** A skill the finder suggests for a task, with why it fits ("" when the finder fell back to plain search). */
/** `score`: how well it fits the task, out of 10 (server/src/ggskills/finder/score.py). */
export type SuggestedSkill = Skill & { reason: string; score?: number };
export const recommendSkills = (task: string) =>
  post<{ skills: SuggestedSkill[] }>("/api/skills/recommend", { task }).then((r) => r.skills);
export const disconnectChatGPT = () => request<void>("/api/me/chatgpt", { method: "DELETE" });
export const acknowledgeChatGPTWelcome = () => post<void>("/api/me/chatgpt/welcome");
export const giveConsent = () => post<void>("/api/me/consent");
export const getOptions = () => request<Options>("/api/options");
export type SkillQuery = { category?: string; offset?: number; minStars?: number; sort?: string };
export const getSkills = (
  q = "",
  limit = 20,
  signal?: AbortSignal,
  { category = "", offset = 0, minStars = 0, sort = "popular" }: SkillQuery = {},
) =>
  request<Skill[]>(
    `/api/skills?${new URLSearchParams({
      q,
      category,
      min_stars: String(minStars),
      sort,
      limit: String(limit),
      offset: String(offset),
    })}`,
    { signal },
  );
export type SkillCategories = { total: number; categories: { name: string; count: number }[] };
export const getSkillCategories = (signal?: AbortSignal) =>
  request<SkillCategories>("/api/skill-categories", { signal });
export const getLeaderboard = (harness = "", model = "") =>
  request<Leaderboard>(`/api/leaderboard?${new URLSearchParams({ harness, model })}`);

/** Who wrote a person's answer; sent only once the puzzle is over. */
export type Credit = { author: string; year: number; url: string; license: string; license_url: string };
export type GameSkill = { name: string; url: string; does: string };
type RoundPlay = {
  question: string;
  /** Guesses so far. */
  tries: number;
  elapsed_ms: number;
  /** Put aside with the clock stopped; the question and answers stay empty until it is started again. */
  paused: boolean;
  done: boolean;
  found: boolean | null;
  /** Null until the round is done. */
  stars: number | null;
  max_stars: number;
};
/** `by` stays null until the answer is turned over. */
export type GameAnswer = { text: string; by: "person" | "ai" | null; credit?: Credit };
/** Four people and one AI: find the AI. Three stars for the first try, down to none when it got away. */
export type ImposterPlay = RoundPlay & {
  kind: "imposter";
  year: number;
  answers: GameAnswer[];
  max_tries: number;
  reveal: {
    with_skill: boolean;
    skill: GameSkill;
    model: string;
    /** The AI's answer to the same question the other way: without the skill if this one had it, or with it. */
    first_try_rate: number | null;
  } | null;
};
/** Two answers by the same AI, one written with a skill. One vote for the better one, which earns no stars. */
export type BetterPlay = RoundPlay & {
  kind: "better";
  answers: { text: string; by: "skill" | "plain" | null }[];
  /** Where the answer they voted for is; null until they vote. */
  favorite: number | null;
  /** `liked_rate` is the share of votes for the answer with the skill; null until enough are in. */
  reveal: { skill: GameSkill; model: string; liked_rate: number | null } | null;
};
export type GamePlay = ImposterPlay | BetterPlay;
/** `category` and `play` are null until the player starts the round. */
export type GameRound = { kind: GamePlay["kind"]; category: string | null; play: GamePlay | null };
/** The current day's rounds. `result` comes once every round is done. */
export type Game = {
  number: number;
  day: string;
  next_at: string | null;
  streak: number;
  rounds: GameRound[];
  /** `rank` is the place this result has, or would have, in the week among signed-in players. */
  result: { stars: number; max_stars: number; time_ms: number; rank: number } | null;
};
export type GameRow = {
  rank: number;
  name: string;
  /** This week's. */
  points: number;
  streak: number;
  level: string;
  you: boolean;
};
export type GameBoard = {
  days_left: number;
  /** The top ones, and the player's own with the one above it. */
  rows: GameRow[];
  /** The points each level takes, from all weeks together. */
  levels: { name: string; points: number }[];
};
export const getGame = () => request<Game>("/api/game");
export const startRound = (number: number, round: number) => post<Game>("/api/game/start", { number, round });
export const pauseRound = (number: number, round: number) => post<Game>("/api/game/pause", { number, round });
/** `turn` is how many guesses came before this one, so one sent twice counts once. */
export const guessGame = (number: number, round: number, position: number, turn: number) =>
  post<Game>("/api/game/guess", { number, round, position, turn });
export const getGameBoard = () => request<GameBoard>("/api/game/leaderboard");

export const createChat = (b: NewChat) => post<{ id: string }>("/api/chats", b);
export const getChat = (id: string) => request<Chat>(`/api/chats/${encodeURIComponent(id)}`);
export const voteChat = (id: string, choice: Choice) =>
  post<Chat>(`/api/chats/${encodeURIComponent(id)}/vote`, { choice });
export const sendFollowUp = (id: string, text: string) =>
  post<{ turn: number }>(`/api/chats/${encodeURIComponent(id)}/messages`, { text });
export const stopChat = (id: string) => post<Chat>(`/api/chats/${encodeURIComponent(id)}/stop`);
export const getMyChats = () => request<ChatSummary[]>("/api/my/chats");
export const logout = () => post<void>("/auth/logout");
export const devLogin = (login: string) => post<Me>("/auth/dev-login", { login });

export const chatFileUrl = (id: string, side: Side, path: string) =>
  `/api/chats/${encodeURIComponent(id)}/files/${side}/${path.split("/").map(encodeURIComponent).join("/")}`;

/** The ways to sign in that are set up on this server. */
export type SignInMethods = { google: boolean; github: boolean; email: boolean };
export const getSignInMethods = () => request<SignInMethods>("/auth/methods");
/** Emails a sign-in code. A local stack sends no email and answers with the code. */
export const sendCode = (email: string) => post<{ local_code?: string }>("/auth/email/send", { email });
export const enterCode = (code: string) => post<Me>("/auth/email/verify", { code });
export const setName = (name: string) => post<Me>("/api/me/name", { name });

export const GOOGLE_LOGIN_URL = "/auth/google/login";
export const GITHUB_LOGIN_URL = "/auth/github/login";
export const CHATGPT_LOGIN_URL = "/auth/chatgpt/login";
export const CHATGPT_USAGE_URL = "https://chatgpt.com/settings/usage";

/** Sends the browser to sign in; the start page restores what was typed in it afterwards. */
export function signIn() {
  markSigningIn();
  window.location.assign("/signin");
}

function parse<T>(ev: Event): T | null {
  try {
    return JSON.parse((ev as MessageEvent<string>).data) as T;
  } catch {
    return null;
  }
}

/** Follows a chat live. Returns a function that closes the stream. */
export function openChatStream(
  id: string,
  onEvent: (e: ChatEvent) => void,
  onStatus: (s: StreamStatus) => void,
  onError?: () => void,
  onFiles?: (files: ChatFiles) => void,
): () => void {
  const source = new EventSource(`/api/chats/${encodeURIComponent(id)}/stream`);
  source.addEventListener("chat", (ev) => {
    const e = parse<ChatEvent>(ev);
    if (e) onEvent(e);
  });
  // each side's files, sent when they change: a side's files are stored as soon as that side ends
  source.addEventListener("files", (ev) => {
    const files = parse<ChatFiles>(ev);
    if (files && Array.isArray(files.a) && Array.isArray(files.b)) onFiles?.(files);
  });
  source.addEventListener("status", (ev) => {
    const status = parse<StreamStatus>(ev);
    if (!status) return;
    onStatus(status);
    // The server ends the stream at a final status; stop EventSource from reconnecting.
    if (["voted", "void", "auto"].includes(status.status)) source.close();
  });
  source.addEventListener("error", () => onError?.());
  return () => source.close();
}
