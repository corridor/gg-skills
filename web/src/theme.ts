/**
 * Light or dark Paper. The page follows the computer's setting until the visitor picks one with the toggle; their
 * pick is remembered in this browser.
 */
export type Theme = "light" | "dark";

const KEY = "gg-theme";

function stored(): Theme | null {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

function systemQuery(): MediaQueryList | null {
  return typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
}

function apply(theme: Theme) {
  document.documentElement.setAttribute("data-theme", theme);
}

export function currentTheme(): Theme {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

/** Sets the theme at load and keeps following the computer's setting while the visitor hasn't picked one. */
export function startTheme() {
  const query = systemQuery();
  apply(stored() ?? (query?.matches ? "dark" : "light"));
  query?.addEventListener("change", (e) => {
    if (!stored()) apply(e.matches ? "dark" : "light");
  });
}

/** The visitor's pick, kept for next time. */
export function chooseTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // Storage can be off (private mode); the choice still applies to this page.
  }
  apply(theme);
}
