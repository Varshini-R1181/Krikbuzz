(() => {
  let preference = null;
  try {
    preference = window.localStorage.getItem("krikbuzz_theme");
  } catch {
    // Use the dark default when storage is unavailable.
  }

  const theme = preference === "dark" || preference === "light" ? preference : "dark";
  document.documentElement.dataset.theme = theme;
})();
