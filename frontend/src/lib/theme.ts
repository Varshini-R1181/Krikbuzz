export type Theme = "dark" | "light";

export const THEME_STORAGE_KEY = "krikbuzz_theme";

export interface ThemeStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

interface ThemeRoot {
  dataset: { theme?: string };
}

function getBrowserStorage(): ThemeStorage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function readThemePreference(
  storage: ThemeStorage | null = getBrowserStorage(),
): Theme | null {
  try {
    const preference = storage?.getItem(THEME_STORAGE_KEY);
    return preference === "dark" || preference === "light" ? preference : null;
  } catch {
    return null;
  }
}

export function saveThemePreference(
  theme: Theme,
  storage: ThemeStorage | null = getBrowserStorage(),
): boolean {
  try {
    if (!storage) return false;
    storage.setItem(THEME_STORAGE_KEY, theme);
    return true;
  } catch {
    return false;
  }
}

export function resolveTheme(preference: Theme | null, prefersDark: boolean): Theme {
  return preference ?? (prefersDark ? "dark" : "light");
}

export function getThemeToggleLabel(theme: Theme): string {
  return theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
}

export function getInitialTheme(
  root: ThemeRoot | null = typeof document === "undefined" ? null : document.documentElement,
  storage: ThemeStorage | null = getBrowserStorage(),
  prefersDark =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches,
): Theme {
  if (root?.dataset.theme === "dark" || root?.dataset.theme === "light") {
    return root.dataset.theme;
  }
  return resolveTheme(readThemePreference(storage), prefersDark);
}

export function applyTheme(theme: Theme, root: ThemeRoot | null = typeof document === "undefined" ? null : document.documentElement): void {
  if (root) root.dataset.theme = theme;
}
