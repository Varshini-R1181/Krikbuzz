export const INTRO_SESSION_KEY = "krikbuzz_intro_seen";
export const STANDARD_INTRO_DURATION_MS = 1660;
export const REDUCED_INTRO_DURATION_MS = 180;

export interface SessionStorageLike {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => void;
}

export function claimIntroForSession(storage: SessionStorageLike | null): boolean {
  if (!storage) return false;
  try {
    if (storage.getItem(INTRO_SESSION_KEY) === "1") return false;
    storage.setItem(INTRO_SESSION_KEY, "1");
    return true;
  } catch {
    return false;
  }
}

export function getIntroDuration(reducedMotion: boolean): number {
  return reducedMotion ? REDUCED_INTRO_DURATION_MS : STANDARD_INTRO_DURATION_MS;
}
