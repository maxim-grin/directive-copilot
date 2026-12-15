export type Theme = "auto" | "light" | "dark";

const KEY = "theme";

/** Returns the stored choice; "auto" when nothing valid is stored or storage is blocked. */
export function getTheme(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "auto";
  } catch {
    return "auto";
  }
}

/** Sets `data-theme` on the root without touching storage. */
export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "auto") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
}

/** Applies and remembers a choice; "auto" forgets it. Storage failures are ignored. */
export function setTheme(theme: Theme): void {
  applyTheme(theme);
  try {
    if (theme === "auto") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    // Private mode: the choice holds for this page only.
  }
}
