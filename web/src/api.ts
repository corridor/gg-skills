export type Me = {
  /** What the leaderboard calls them; null until they choose, for someone who signed in with a code. */
  name: string | null;
  /** Null without a GitHub account. */
  github_login: string | null;
  /** The address they sign in with; null with GitHub alone. */
  email: string | null;
  /** Their picture at Google. */
  picture: string | null;
  is_admin: boolean;
  consented: boolean;
};

export type Harness = { id: string; label: string; models: string[] };
/** `harnesses`: what gg-login can run on the visitor's own computer, on their own subscription. */
export type Options = { harnesses: Harness[] };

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

export const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });

export type Spend = {
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  cost_usd: number;
};
/** What an admin's own chats cost, back when chats ran on our API keys. */
export type Usage = {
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

export const logout = () => post<void>("/auth/logout");
export const devLogin = (login: string) => post<Me>("/auth/dev-login", { login });

/** The ways to sign in that are set up on this server. */
export type SignInMethods = { google: boolean; github: boolean; email: boolean };
export const getSignInMethods = () => request<SignInMethods>("/auth/methods");
/** Emails a sign-in code. A local stack sends no email and answers with the code. */
export const sendCode = (email: string) => post<{ local_code?: string }>("/auth/email/send", { email });
export const enterCode = (code: string) => post<Me>("/auth/email/verify", { code });
export const setName = (name: string) => post<Me>("/api/me/name", { name });

export const GOOGLE_LOGIN_URL = "/auth/google/login";
export const GITHUB_LOGIN_URL = "/auth/github/login";
