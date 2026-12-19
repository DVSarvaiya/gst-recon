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
    const prefersDark =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    const isDark = saved ? saved === "dark" : prefersDark;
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
        className="border-b sticky top-0 z-30"
        style={{
          backgroundColor: "var(--bg-surface)",
          borderColor: "var(--border-color)",
        }}
      >
        <div className="mx-auto flex w-full max-w-[1680px] flex-wrap xl:flex-nowrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3 shrink-0">
            <Link
              href="/"
              className="text-xl font-bold tracking-tight text-slate-900 dark:text-white"
            >
              GST Recon AI
            </Link>
            {user && (
              <span className="rounded-md bg-teal-50 px-2.5 py-1 text-xs sm:text-sm font-medium text-teal-900 dark:bg-teal-950 dark:text-teal-200">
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
                  className={`rounded-md px-3 py-2 text-sm font-medium transition-colors min-h-[38px] inline-flex items-center whitespace-nowrap ${
                    active
                      ? "bg-teal-700 text-white"
                      : "text-slate-700 hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-slate-800 dark:hover:text-white"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={toggleTheme}
              className="rounded-md border px-3 py-2 text-sm font-medium min-h-[38px] text-slate-800 hover:bg-slate-100 dark:text-slate-100 dark:hover:bg-slate-800 whitespace-nowrap"
              style={{ borderColor: "var(--border-color)" }}
            >
              {dark ? "Light mode" : "Dark mode"}
            </button>
            {user ? (
              <button
                type="button"
                onClick={logout}
                className="rounded-md border px-3 py-2 text-sm font-medium min-h-[38px] text-slate-800 hover:bg-slate-100 dark:text-slate-100 dark:hover:bg-slate-800 whitespace-nowrap"
                style={{ borderColor: "var(--border-color)" }}
              >
                Sign out ({user.name.split(" ")[0]})
              </button>
            ) : (
              <Link
                href="/login"
                className="rounded-md bg-teal-700 px-3.5 py-2 text-sm font-medium text-white hover:bg-teal-800 min-h-[38px] inline-flex items-center whitespace-nowrap"
              >
                Sign in
              </Link>
            )}
          </div>
        </div>
      </header>

      <main
        id="main-content"
        tabIndex={-1}
        className="mx-auto w-full max-w-[1680px] flex-1 px-4 py-6 sm:px-6 lg:px-8"
      >
        {children}
      </main>

      <footer
        className="border-t px-4 py-3.5 text-center text-sm"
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
