import type { Game } from "./api";

/** 41000 is "0:41"; an hour or more is "1:02:03". */
export function clock(ms: number): string {
  const s = Math.floor(ms / 1000);
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor(s / 60) % 60;
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** How long until the next game, as "6h 12m", or null once it is due. */
export function wait(nextAt: string, now: number): string | null {
  const minutes = Math.ceil((new Date(nextAt).getTime() - now) / 60000);
  if (minutes <= 0) return null;
  const h = Math.floor(minutes / 60);
  return h ? `${h}h ${minutes % 60}m` : `${minutes}m`;
}

export const days = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;

const SQUARES = ["🟥", "🟨", "🟩"];

/** What a player shares: how the rounds with stars went, and nothing that gives them away. */
export function shareText(game: Game, origin: string): string {
  if (!game.result) return "";
  const { stars, max_stars, time_ms } = game.result;
  const squares = game.rounds
    .filter(({ play }) => play && play.max_stars > 0)
    .map(({ play }) => SQUARES[play?.stars ?? 0])
    .join("");
  const streak = game.streak > 1 ? `\n🔥 ${days(game.streak)} in a row` : "";
  return `GG Skills daily #${game.number}\n⭐ ${stars}/${max_stars} in ${clock(time_ms)}\n${squares}${streak}\n${origin}`;
}

export const reducedMotion = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
