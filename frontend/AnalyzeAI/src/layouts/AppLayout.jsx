import React from "react";
import AppNavbar from "@/components/AppNavbar";

/**
 * The single owner of page chrome: background, container width and vertical rhythm.
 * size: "form" (sign-in) | "content" (reading) | "default" (most pages) | "wide" (tables)
 */
const CONTAINERS = {
  form: "max-w-[28rem]",
  content: "max-w-[44rem]",
  default: "max-w-5xl",
  wide: "max-w-6xl",
};

export default function AppLayout({ children, size = "default", className = "" }) {
  return (
    <div className="flex min-h-dvh flex-col bg-canvas text-ink">
      <AppNavbar />
      <main className={`mx-auto w-full flex-1 px-4 py-10 sm:px-6 ${CONTAINERS[size]} ${className}`}>
        {children}
      </main>
      <footer className="border-t border-line px-4 py-6 text-center text-sm text-ink-muted">
        AnalyzeAI. Clear sales reports for small shops.
      </footer>
    </div>
  );
}
