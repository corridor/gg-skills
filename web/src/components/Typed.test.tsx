import { breathLooks } from "./Typed";

test("once written the line eases into a breathing prism gradient", () => {
  const start = breathLooks(8, 0);
  expect(start.every((l) => l.opacity === 1 && l.color.includes("0%"))).toBe(true); // plain ink at first
  const later = Array.from({ length: 40 }, (_, k) => breathLooks(8, 800 + k * 100));
  const opacities = later.flat().map((l) => l.opacity);
  expect(Math.min(...opacities)).toBeLessThan(0.6); // letters fade
  expect(Math.max(...opacities)).toBeGreaterThan(0.95); // and come back
  expect(later[0][0].color).toContain("var(--prism-");
});
