import type { Game, GamePlay } from "./api";
import { clock, shareText, wait } from "./game";

const game = (stars: number[], streak = 1, most = stars.map(() => 2)): Game => ({
  number: 12,
  day: "2026-12-28",
  next_at: null,
  streak,
  rounds: stars.map((n, i) => ({
    kind: most[i] === 2 ? "imposter" : "better",
    category: `Category ${i}`,
    play: { stars: n, max_stars: most[i] } as GamePlay,
  })),
  result: {
    stars: stars.reduce((a, b) => a + b),
    max_stars: most.reduce((a, b) => a + b),
    time_ms: 221900,
    rank: 1,
  },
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
  expect(shareText(game([2, 1, 1, 0, 2], 3), "https://x.test")).toBe(
    "GG Skills daily #12\n⭐ 6/10 in 3:41\n🟩🟨🟨🟥🟩\n🔥 3 days in a row\nhttps://x.test",
  );
  // a vote has no stars, so no square either
  expect(shareText(game([1, 0, 2, 0], 1, [2, 0, 2, 0]), "https://x.test")).toBe(
    "GG Skills daily #12\n⭐ 3/4 in 3:41\n🟨🟩\nhttps://x.test",
  );
  expect(shareText({ ...game([2, 2, 2, 2, 2]), result: null }, "https://x.test")).toBe("");
});
