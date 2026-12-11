(() => {
  const key = "labops-theme";
  let stored = "";
  try {
    stored = localStorage.getItem(key) || "";
  } catch {
    stored = "";
  }
  const systemLight = window.matchMedia?.("(prefers-color-scheme: light)").matches;
  const theme = stored === "light" || stored === "dark" ? stored : systemLight ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.themeSource = stored || "system";
})();
