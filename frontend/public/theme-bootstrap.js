(() => {
  let preference = null;
  try {
    preference = window.localStorage.getItem("krikbuzz_theme");
  } catch {
    // Use the system preference when storage is unavailable.
  }

  const prefersDark =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  const theme =
    preference === "dark" || preference === "light"
      ? preference
      : prefersDark
        ? "dark"
        : "light";

  document.documentElement.dataset.theme = theme;
})();
