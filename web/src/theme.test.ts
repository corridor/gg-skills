import { chooseTheme, currentTheme, startTheme } from "./theme";

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});
afterEach(() => vi.unstubAllGlobals());

test("it starts light, on a computer set to dark too", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => {} }));
  startTheme();
  expect(currentTheme()).toBe("light");
});

test("a pick is kept for next time", () => {
  startTheme();
  chooseTheme("dark");
  expect(currentTheme()).toBe("dark");
  document.documentElement.removeAttribute("data-theme");
  startTheme();
  expect(currentTheme()).toBe("dark");
});
