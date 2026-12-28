// Loaded before the page draws, so a saved theme never flashes the wrong colours.
try {
  const saved = localStorage.getItem("decisionvault.theme");
  if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
} catch (_) {
  // Storage can be unavailable; the system theme is used then.
}
