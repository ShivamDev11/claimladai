import { useState } from "react";
import { NavLink, Link } from "react-router-dom";

export default function SiteLayout({ children }) {
  const [navigationOpen, setNavigationOpen] = useState(false);
  return (
    <div className="app-shell">
      <header className="site-header">
        <nav className="navbar navbar-expand-md">
          <div className="container app-container">
            <Link to="/" className="brand-lockup" aria-label="ClaimLadai home">
              <span className="brand-mark" aria-hidden="true">C</span>
              <span>Claim<span className="brand-accent">Ladai</span></span>
            </Link>
            <button
              className="navbar-toggler"
              type="button"
              aria-controls="mainNavigation"
              aria-expanded={navigationOpen}
              aria-label="Toggle navigation"
              onClick={() => setNavigationOpen((open) => !open)}
            >
              <span className="navbar-toggler-icon" />
            </button>
            <div className={`navbar-collapse ${navigationOpen ? "navigation-open" : ""}`} id="mainNavigation">
              <div className="navbar-nav ms-auto align-items-md-center">
                <NavLink to="/about" onClick={() => setNavigationOpen(false)} className="nav-link">How it works</NavLink>
                <NavLink to="/investigation/new" onClick={() => setNavigationOpen(false)} className="nav-link">New investigation</NavLink>
                <Link to="/investigation/new" onClick={() => setNavigationOpen(false)} className="btn btn-primary btn-sm nav-cta">
                  Get started <span aria-hidden="true">→</span>
                </Link>
              </div>
            </div>
          </div>
        </nav>
      </header>

      <main>{children}</main>

      <footer className="site-footer">
        <div className="container app-container footer-inner">
          <div>
            <Link to="/" className="brand-lockup footer-brand">
              <span className="brand-mark" aria-hidden="true">C</span>
              <span>Claim<span className="brand-accent">Ladai</span></span>
            </Link>
            <p className="footer-note">Clarity for your next conversation with your insurer.</p>
          </div>
          <div className="footer-disclaimer">
            Preliminary AI-assisted information only. Not legal advice and no outcome is guaranteed.
          </div>
        </div>
      </footer>
    </div>
  );
}
