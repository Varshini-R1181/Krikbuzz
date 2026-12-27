import type { MouseEvent } from "react";
import { routePath, type AppRoute } from "../lib/routes";

interface LegalFooterProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
}

export default function LegalFooter({ activeRoute, onNavigate }: LegalFooterProps) {
  function handleLinkClick(event: MouseEvent<HTMLAnchorElement>, target: AppRoute) {
    // Allow modified clicks (new tab/window) to behave like normal links.
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
      return;
    }
    event.preventDefault();
    onNavigate(target);
  }

  return (
    <footer className="app-footer" aria-label="Legal and contact links">
      <div className="footer-links">
        {activeRoute !== "match" && (
          <a
            href={routePath("match")}
            className="footer-link"
            onClick={(e) => handleLinkClick(e, "match")}
          >
            Match
          </a>
        )}
        <a
          href={routePath("privacy")}
          className={`footer-link ${activeRoute === "privacy" ? "footer-link-active" : ""}`}
          aria-current={activeRoute === "privacy" ? "page" : undefined}
          onClick={(e) => handleLinkClick(e, "privacy")}
        >
          Privacy Policy
        </a>
        <a
          href={routePath("terms")}
          className={`footer-link ${activeRoute === "terms" ? "footer-link-active" : ""}`}
          aria-current={activeRoute === "terms" ? "page" : undefined}
          onClick={(e) => handleLinkClick(e, "terms")}
        >
          Terms of Use
        </a>
      </div>
      <p className="footer-note">Krikbuzz Live · Simulated demo cricket app</p>
    </footer>
  );
}
