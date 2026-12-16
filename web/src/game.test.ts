import type { Game, GamePlay } from "./api";
import { clock, shareText, wait } from "./game";

const game = (stars: number[], streak = 1): Game => ({
  number: 12,
  day: "2026-12-28",
  next_at: null,
  streak,
  rounds: stars.map((n, i) => ({ category: `Category ${i}`, play: { stars: n } as GamePlay })),
  result: { stars: stars.reduce((a, b) => a + b), time_ms: 221900, rank: 1 },
});

it("shows times as minutes and seconds", () => {
  expect([0, 9000, 41900, 600000, 3723000].map(clock)).toEqual(["0:00", "0:09", "0:41", "10:00", "1:02:03"]);
});

it("counts down to the next game", () => {
  const now = Date.parse("2026-12-28T17:48:00Z");
  expect(wait("2026-12-29T00:00:00+00:00", now)).toBe("6h 12m");
  expect(wait("2026-12-28T18:00:00Z", now)).toBe("12m");
  expect(wait("2026-12-28T17:48:00Z", now)).toBeNull();
});

it("shares the score without giving the rounds away", () => {
  expect(shareText(game([3, 2, 1, 0, 3], 3), "https://x.test")).toBe(
    "Imposter #12\n⭐ 9/15 in 3:41\n🟩🟨🟧🟥🟩\n🔥 3 days in a row\nhttps://x.test",
  );
  expect(shareText({ ...game([3, 3, 3, 3, 3]), result: null }, "https://x.test")).toBe("");
});
