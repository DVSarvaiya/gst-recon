"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import React, { useEffect, useState } from "react";
import { useAuth } from "@/hooks/useAuth";

const NAV_LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/upload", label: "Upload" },
  { href: "/review", label: "Review Queue" },
  { href: "/needs-review", label: "Needs Review" },
  { href: "/vendors", label: "Vendors" },
  { href: "/assistant", label: "Assistant" },
  { href: "/knowledge", label: "Knowledge Base" },
  { href: "/reports", label: "Reports" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const [dark, setDark] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem("gst_recon_theme");
    const isDark = saved === "dark";
    setDark(isDark);
    document.documentElement.dataset.theme = isDark ? "dark" : "light";
  }, []);

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.dataset.theme = next ? "dark" : "light";
    localStorage.setItem("gst_recon_theme", next ? "dark" : "light");
  };

  return (
    <div className="min-h-screen flex flex-col">
      <a
        href="#main-content"
        className="visually-hidden focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-teal-700 focus:px-3 focus:py-2 focus:text-white"
      >
        Skip to main content
      </a>

      <header
        className="border-b px-4 py-3 sticky top-0 z-30"
        style={{
          backgroundColor: "var(--bg-surface)",
          borderColor: "var(--border-color)",
        }}
      >
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Link href="/" className="text-lg font-bold tracking-tight">
              GST Recon AI
            </Link>
            {user && (
              <span className="rounded-md bg-teal-50 px-2 py-0.5 text-xs font-medium text-teal-800 dark:bg-teal-950 dark:text-teal-300">
                {user.tenant_name} · {user.role}
              </span>
            )}
          </div>

          <nav aria-label="Primary" className="flex flex-wrap items-center gap-1">
            {NAV_LINKS.map((item) => {
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors min-h-[36px] inline-flex items-center ${
                    active
                      ? "bg-teal-700 text-white"
                      : "hover:bg-slate-100 dark:hover:bg-slate-800"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              className="rounded-md border px-2.5 py-1.5 text-xs font-medium min-h-[36px]"
              style={{ borderColor: "var(--border-color)" }}
            >
              {dark ? "Light mode" : "Dark mode"}
            </button>
            {user ? (
              <button
                type="button"
                onClick={logout}
                className="rounded-md border px-2.5 py-1.5 text-xs font-medium min-h-[36px]"
                style={{ borderColor: "var(--border-color)" }}
              >
                Sign out ({user.name.split(" ")[0]})
              </button>
            ) : (
              <Link
                href="/login"
                className="rounded-md bg-teal-700 px-3 py-1.5 text-xs font-medium text-white min-h-[36px] inline-flex items-center"
              >
                Sign in
              </Link>
            )}
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        {children}
      </main>

      <footer
        className="border-t px-4 py-3 text-center text-xs"
        style={{
          borderColor: "var(--border-color)",
          color: "var(--text-secondary)",
        }}
      >
        Educational &amp; synthetic data project. Reference material only, not tax advice; verify all filings with a qualified professional.
      </footer>
    </div>
  );
}
