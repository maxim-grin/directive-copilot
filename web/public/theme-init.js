/* global localStorage, document */
// Blocking, external script: runs before first paint so a saved Light or Dark
// never flashes the system theme. Mirrors getTheme() in src/theme.ts.
try {
  var t = localStorage.getItem("theme");
  if (t === "light" || t === "dark")
    document.documentElement.setAttribute("data-theme", t);
} catch {
  // Storage blocked: stay on Auto.
}
