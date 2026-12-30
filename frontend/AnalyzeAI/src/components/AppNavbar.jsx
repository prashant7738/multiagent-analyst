import React, { useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { Menu, X } from "lucide-react";
import Button from "@/components/ui/button";
import LLMHealthIndicator from "@/components/LLMHealthIndicator";
import ThemeToggle from "@/components/ThemeToggle";
import { useAuth } from "@/contexts/AuthContext";

const NAV_ITEMS = [
  { label: "Home", to: "/" },
  { label: "Analyze", to: "/analyze" },
  { label: "History", to: "/history" },
];

const linkClass = ({ isActive }) =>
  `rounded-control px-3 py-2 text-sm font-medium transition-colors ${
    isActive ? "bg-accent-subtle text-accent-ink" : "text-ink-secondary hover:bg-raised hover:text-ink"
  }`;

export default function AppNavbar() {
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);

  const close = () => setMenuOpen(false);
  const signOut = () => { close(); logout(); navigate("/"); };

  return (
    <header className="sticky top-0 z-50 border-b border-line bg-canvas">
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-4 px-4 sm:px-6">
        <Link to="/" className="shrink-0 font-heading text-lg font-bold tracking-tight text-ink">
          Analyze<span className="text-accent-ink">AI</span>
        </Link>

        <nav className="hidden items-center gap-1 md:flex" aria-label="Primary">
          {NAV_ITEMS.map((item) => <NavLink key={item.to} to={item.to} end={item.to === "/"} className={linkClass}>{item.label}</NavLink>)}
        </nav>

        <div className="ml-auto flex shrink-0 items-center gap-2">
          {user && <LLMHealthIndicator />}
          <ThemeToggle />
          <div className="hidden items-center gap-2 md:flex">
            {user ? (
              <>
                <NavLink to="/profile" title={`${user.name} (${user.email})`} className={linkClass}>
                  <span className="block max-w-32 truncate">{user.name?.split(" ")[0] || "Profile"}</span>
                </NavLink>
                <Button variant="ghost" onClick={signOut}>Log out</Button>
              </>
            ) : (
              <>
                <Button variant="ghost" as={Link} to="/login">Sign in</Button>
                <Button as={Link} to="/signup">Create account</Button>
              </>
            )}
          </div>
          <button
            type="button" onClick={() => setMenuOpen((o) => !o)}
            aria-expanded={menuOpen} aria-controls="mobile-menu" aria-label={menuOpen ? "Close menu" : "Open menu"}
            className="inline-flex h-10 w-10 items-center justify-center rounded-control text-ink-secondary hover:bg-raised hover:text-ink md:hidden"
          >
            {menuOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
      </div>

      {menuOpen && (
        <nav id="mobile-menu" aria-label="Mobile" className="flex flex-col gap-1 border-t border-line px-4 py-3 md:hidden">
          {[...NAV_ITEMS, ...(user ? [{ label: "Profile", to: "/profile" }] : [{ label: "Sign in", to: "/login" }, { label: "Create account", to: "/signup" }])].map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} onClick={close} className={linkClass}>{item.label}</NavLink>
          ))}
          {user && (
            <button type="button" onClick={signOut} className="rounded-control px-3 py-2 text-left text-sm font-medium text-ink-secondary hover:bg-raised">Log out</button>
          )}
        </nav>
      )}
    </header>
  );
}
