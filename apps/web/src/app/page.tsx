"use client";

import Link from "next/link";
import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiFetch } from "@/lib/api";
import { ReconciliationSummary } from "@/lib/types";
import { useAuth } from "@/hooks/useAuth";

const PIE_COLORS = ["#0f766e", "#14b8a6", "#f59e0b", "#ef4444", "#8b5cf6", "#64748b"];

export default function DashboardPage() {
  const { user, ready } = useAuth();
  const isViewer = user?.role === "viewer";
  const [summary, setSummary] = useState<ReconciliationSummary | null>(null);
  const [error, setError] = useState("");
  const [carryMsg, setCarryMsg] = useState("");
  const [loading, setLoading] = useState(true);

  const loadLatest = async () => {
    const list = await apiFetch<Array<{ id: number }>>("/reconciliations");
    if (list.length === 0) {
      setSummary(null);
      return;
    }
    const latest = await apiFetch<ReconciliationSummary>(`/reconciliations/${list[0].id}/summary`);
    setSummary(latest);
  };

  useEffect(() => {
    if (!ready) return;
    if (!user) {
      setLoading(false);
      return;
    }

    const load = async () => {
      try {
        await loadLatest();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load dashboard");
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, [user, ready]);

  useEffect(() => {
    if (!summary || (summary.status !== "queued" && summary.status !== "running")) return;
    const timer = setInterval(() => {
      void apiFetch<ReconciliationSummary>(`/reconciliations/${summary.id}/summary`)
        .then(setSummary)
        .catch(() => {});
    }, 1000);
    return () => clearInterval(timer);
  }, [summary]);

  const handleCarryForward = async () => {
    if (!summary) return;
    setCarryMsg("");
    try {
      const res = await apiFetch<{ carried_count: number; target_period: string }>(
        `/reconciliations/${summary.id}/carry-forward`,
        { method: "POST", body: JSON.stringify({}) }
      );
      setCarryMsg(
        `Carried forward ${res.carried_count} unresolved item(s) to period ${res.target_period}.`
      );
      await loadLatest();
    } catch (err) {
      setCarryMsg(err instanceof Error ? err.message : "Carry-forward failed");
    }
  };

  if (!ready || loading) {
    return (
      <div className="space-y-4">
        <div className="h-9 w-72 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {[1, 2, 3, 4, 5].map((n) => (
            <div key={n} className="h-32 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
          ))}
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div
        className="mx-auto max-w-2xl rounded-xl border p-10 text-center"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h1 className="text-3xl font-bold">GST Invoice Reconciliation Platform</h1>
        <p className="mt-3 text-base" style={{ color: "var(--text-secondary)" }}>
          Sign in to inspect the seeded demo workspace (Apex Trading Co) or upload purchase registers and GSTR-2B files.
        </p>
        <Link
          href="/login"
          className="mt-6 inline-flex rounded-md bg-teal-700 px-6 py-3 text-base font-semibold text-white hover:bg-teal-800"
        >
          Open Demo Sign-in
        </Link>
      </div>
    );
  }

  if (error) {
    return <p role="alert" className="text-base font-medium text-rose-700 dark:text-rose-400">{error}</p>;
  }

  if (!summary) {
    return (
      <div
        className="rounded-xl border p-10 text-center"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h1 className="text-2xl font-bold">No reconciliations run yet</h1>
        <p className="mt-2 text-base" style={{ color: "var(--text-secondary)" }}>
          Upload your purchase register and GSTR-2B JSON to start reconciling.
        </p>
        <Link
          href="/upload"
          className="mt-5 inline-flex rounded-md bg-teal-700 px-5 py-2.5 text-base font-medium text-white hover:bg-teal-800"
        >
          Go to Upload Wizard
        </Link>
      </div>
    );
  }

  const byType = summary.summary?.by_type || {};
  const statusChartData = [
    { name: "Exact Match", value: summary.summary?.matched_exact || 0 },
    ...Object.entries(byType).map(([k, v]) => ({
      name: k.replaceAll("_", " "),
      value: v,
    })),
  ];

  const supplierChartData = summary.top_suppliers_at_risk.map((s) => ({
    name: s.supplier_name.slice(0, 16),
    risk: Number(s.amount_at_risk),
  }));

  const tooltipStyle = {
    backgroundColor: "var(--bg-surface)",
    borderColor: "var(--border-color)",
    color: "var(--text-primary)",
    borderRadius: "0.5rem",
    fontSize: "0.875rem",
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold">Month-End Dashboard · {summary.period}</h1>
          <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
            Deterministic 6-stage matching results &amp; pending AI-assisted approvals
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Link
            href="/review"
            className="rounded-md bg-teal-700 px-4 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800"
          >
            Work Review Queue ({summary.pending_approvals})
          </Link>
          <button
            type="button"
            disabled={isViewer || summary.pending_approvals === 0}
            onClick={() => void handleCarryForward()}
            className="rounded-md border px-4 py-2.5 text-sm sm:text-base font-medium hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
            style={{ borderColor: "var(--border-color)" }}
          >
            Carry Forward Unresolved
          </button>
          <Link
            href="/reports"
            className="rounded-md border px-4 py-2.5 text-sm sm:text-base font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
            style={{ borderColor: "var(--border-color)" }}
          >
            Export Reports
          </Link>
        </div>
      </div>

      {(summary.status === "queued" || summary.status === "running") && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-lg border border-teal-300 bg-teal-50 px-4 py-3 text-sm font-medium text-teal-900 dark:border-teal-700 dark:bg-teal-950/40 dark:text-teal-200"
        >
          Reconciliation job is currently <strong>{summary.status}</strong> in background worker...
        </div>
      )}

      {summary.status === "failed" && (
        <div
          role="alert"
          className="rounded-lg border border-rose-400 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-900 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
        >
          Reconciliation job failed: {summary.error || "Check worker logs for details."}
        </div>
      )}

      {carryMsg && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-lg border border-teal-300 bg-teal-50 px-4 py-3 text-sm font-medium text-teal-900 dark:border-teal-700 dark:bg-teal-950/40 dark:text-teal-200"
        >
          {carryMsg}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <KpiCard label="Book Invoices" value={String(summary.total_books)} sub={`${summary.total_2b} in GSTR-2B`} />
        <KpiCard
          label="Matched"
          value={String(summary.matched_count)}
          sub="Exact + tolerance"
          tone="text-emerald-700 dark:text-emerald-400"
        />
        <KpiCard
          label="Flagged Items"
          value={String(summary.discrepancy_count)}
          sub={`${summary.needs_review_count} need pairing review`}
          tone="text-amber-700 dark:text-amber-400"
        />
        <KpiCard
          label="Missing in 2B"
          value={String(byType["missing_in_2b"] || 0)}
          sub="Supplier follow-up"
          tone="text-rose-700 dark:text-rose-400"
        />
        <KpiCard
          label="ITC at Risk"
          value={`Rs ${Number(summary.itc_at_risk).toLocaleString("en-IN")}`}
          sub={`${summary.pending_approvals} pending decisions`}
          tone="text-rose-700 dark:text-rose-400"
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section
          className="rounded-xl border p-6"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          <h2 className="text-lg font-semibold">Status Split</h2>
          <div className="mt-4 h-72">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={statusChartData} dataKey="value" nameKey="name" outerRadius={100} label>
                  {statusChartData.map((_, idx) => (
                    <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip contentStyle={tooltipStyle} itemStyle={{ color: "var(--text-primary)" }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section
          className="rounded-xl border p-6"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          <h2 className="text-lg font-semibold">Top Suppliers by ITC at Risk (Rs)</h2>
          <div className="mt-4 h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={supplierChartData}>
                <XAxis dataKey="name" tick={{ fontSize: 12, fill: "var(--text-secondary)" }} />
                <YAxis tick={{ fontSize: 12, fill: "var(--text-secondary)" }} />
                <Tooltip contentStyle={tooltipStyle} itemStyle={{ color: "var(--text-primary)" }} />
                <Bar dataKey="risk" fill="#0f766e" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  tone = "",
}: {
  label: string;
  value: string;
  sub: string;
  tone?: string;
}) {
  return (
    <div
      className="rounded-xl border p-5"
      style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
    >
      <div className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
        {label}
      </div>
      <div className={`mt-1.5 text-3xl font-bold ${tone}`}>{value}</div>
      <div className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
        {sub}
      </div>
    </div>
  );
}
