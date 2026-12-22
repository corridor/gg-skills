/** Light or dark. It is light until the visitor switches with the toggle; their pick is remembered in this browser. */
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

function apply(theme: Theme) {
  document.documentElement.setAttribute("data-theme", theme);
}

export function currentTheme(): Theme {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

/** Sets the theme at load. */
export const startTheme = () => apply(stored() ?? "light");

/** Shows a theme without remembering it, for a page with a pick of its own; `startTheme` puts the visitor's back. */
export const showTheme = apply;

/** The visitor's pick, kept for next time. */
export function chooseTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // Storage can be off (private mode); the choice still applies to this page.
  }
  apply(theme);
}
