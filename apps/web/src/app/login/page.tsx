"use client";

import { useRouter } from "next/navigation";
import React, { useState } from "react";
import { apiFetch } from "@/lib/api";
import { AuthUser } from "@/lib/types";
import { useAuth } from "@/hooks/useAuth";

const DEMO_ACCOUNTS = [
  {
    label: "Meera Patel (Accountant)",
    email: "meera@apextrading.in",
    role: "Uploads files, reviews queue, approves AI drafts",
  },
  {
    label: "Mr. R. Shah (Owner / Viewer)",
    email: "shah@apextrading.in",
    role: "Checks dashboard, ITC at risk, vendor compliance",
  },
  {
    label: "Implementation Admin",
    email: "admin@apextrading.in",
    role: "Manages mapping templates, tolerances, client SOPs",
  },
];

export default function LoginPage() {
  const router = useRouter();
  const { loginSession } = useAuth();
  const [email, setEmail] = useState("meera@apextrading.in");
  const [password, setPassword] = useState("demo1234");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const submitLogin = async (targetEmail: string, targetPassword: string) => {
    setError("");
    setLoading(true);
    try {
      const data = await apiFetch<{ access_token: string; user: AuthUser }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: targetEmail, password: targetPassword }),
      });
      loginSession(data.access_token, data.user);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitLogin(email, password);
  };

  return (
    <div className="mx-auto max-w-xl space-y-6 py-8">
      <div
        className="rounded-xl border p-6 sm:p-8 shadow-sm"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h1 className="text-2xl sm:text-3xl font-bold">Sign in to workspace</h1>
        <p className="mt-1.5 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Select a seeded demo persona or sign in with your tenant credentials.
        </p>

        <form onSubmit={onSubmit} className="mt-6 space-y-4">
          <div>
            <label htmlFor="login-email" className="block text-sm font-medium">
              Email
            </label>
            <input
              id="login-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1.5 w-full rounded-md border px-3.5 py-2.5 text-sm sm:text-base"
              style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm font-medium">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1.5 w-full rounded-md border px-3.5 py-2.5 text-sm sm:text-base"
              style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
            />
          </div>

          {error && (
            <p role="alert" className="text-sm font-medium text-rose-700 dark:text-rose-400">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-md bg-teal-700 px-4 py-2.5 text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {loading ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>

      <div
        className="rounded-xl border p-6"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h2 className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
          One-click Demo Personas (Password: demo1234)
        </h2>
        <div className="mt-3 space-y-2.5">
          {DEMO_ACCOUNTS.map((acc) => (
            <button
              key={acc.email}
              type="button"
              onClick={() => {
                setEmail(acc.email);
                setPassword("demo1234");
                void submitLogin(acc.email, "demo1234");
              }}
              className="w-full rounded-lg border p-3.5 text-left transition hover:border-teal-600 hover:bg-slate-50 dark:hover:bg-slate-800/60"
              style={{ borderColor: "var(--border-color)" }}
            >
              <div className="font-semibold text-base">{acc.label}</div>
              <div className="text-sm" style={{ color: "var(--text-secondary)" }}>
                {acc.email} — {acc.role}
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
