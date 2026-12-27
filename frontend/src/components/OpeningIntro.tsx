import { useEffect, useRef, useState } from "react";
import { claimIntroForSession, getIntroDuration } from "../lib/intro";
import BrandMark from "./BrandMark";

export default function OpeningIntro() {
  const [visible, setVisible] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const initializedRef = useRef(false);
  const shouldPlayRef = useRef(false);

  useEffect(() => {
    if (!initializedRef.current) {
      initializedRef.current = true;
      try {
        shouldPlayRef.current = claimIntroForSession(window.sessionStorage);
      } catch {
        return;
      }
      if (!shouldPlayRef.current) return;
      setVisible(true);
    }
    if (!shouldPlayRef.current) return;

    const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(prefersReducedMotion.matches);

    const dismissTimer = window.setTimeout(
      () => setVisible(false),
      getIntroDuration(prefersReducedMotion.matches)
    );
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setVisible(false);
    };
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.clearTimeout(dismissTimer);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  if (!visible) return null;

  return (
    <div className={`opening-overlay${reducedMotion ? " opening-overlay-reduced" : ""}`}>
      <div className="opening-wipe" aria-hidden="true" />
      <div className="opening-art" aria-hidden="true">
        <BrandMark className="opening-ball" />
        <div className="opening-title">
          <span className="opening-wordmark">Krikbuzz</span>
          <span className="opening-subtitle">LIVE MATCH CENTRE</span>
        </div>
      </div>
      <button
        type="button"
        className="opening-skip"
        onClick={() => setVisible(false)}
        aria-label="Skip opening animation"
      >
        Skip intro
      </button>
    </div>
  );
}
