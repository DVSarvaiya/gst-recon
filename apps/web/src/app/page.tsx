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
  const [summary, setSummary] = useState<ReconciliationSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!ready) return;
    if (!user) {
      setLoading(false);
      return;
    }

    const load = async () => {
      try {
        const list = await apiFetch<Array<{ id: number }>>("/reconciliations");
        if (list.length === 0) {
          setSummary(null);
          return;
        }
        const latest = await apiFetch<ReconciliationSummary>(`/reconciliations/${list[0].id}/summary`);
        setSummary(latest);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load dashboard");
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, [user, ready]);

  if (!ready || loading) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-64 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {[1, 2, 3, 4, 5].map((n) => (
            <div key={n} className="h-28 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
          ))}
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div
        className="mx-auto max-w-xl rounded-xl border p-8 text-center"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h1 className="text-2xl font-bold">GST Invoice Reconciliation Platform</h1>
        <p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>
          Sign in to inspect the seeded demo workspace (Apex Trading Co) or upload purchase registers and GSTR-2B files.
        </p>
        <Link
          href="/login"
          className="mt-5 inline-flex rounded-md bg-teal-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-teal-800"
        >
          Open Demo Sign-in
        </Link>
      </div>
    );
  }

  if (error) {
    return <p role="alert" className="text-rose-600">{error}</p>;
  }

  if (!summary) {
    return (
      <div
        className="rounded-xl border p-8 text-center"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <h1 className="text-xl font-bold">No reconciliations run yet</h1>
        <p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>
          Upload your purchase register and GSTR-2B JSON to start reconciling.
        </p>
        <Link
          href="/upload"
          className="mt-4 inline-flex rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white"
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Month-End Dashboard · {summary.period}</h1>
          <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
            Deterministic 6-stage matching results &amp; pending AI-assisted approvals
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            href="/review"
            className="rounded-md bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800"
          >
            Work Review Queue ({summary.pending_approvals})
          </Link>
          <Link
            href="/reports"
            className="rounded-md border px-4 py-2 text-sm font-medium"
            style={{ borderColor: "var(--border-color)" }}
          >
            Export Reports
          </Link>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <KpiCard label="Book Invoices" value={String(summary.total_books)} sub={`${summary.total_2b} in GSTR-2B`} />
        <KpiCard label="Matched" value={String(summary.matched_count)} sub="Exact + tolerance" tone="text-emerald-600" />
        <KpiCard label="Flagged Items" value={String(summary.discrepancy_count)} sub={`${summary.needs_review_count} need pairing review`} tone="text-amber-600" />
        <KpiCard label="Missing in 2B" value={String(byType["missing_in_2b"] || 0)} sub="Supplier follow-up" tone="text-rose-600" />
        <KpiCard label="ITC at Risk" value={`Rs ${Number(summary.itc_at_risk).toLocaleString("en-IN")}`} sub={`${summary.pending_approvals} pending decisions`} tone="text-rose-700" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section
          className="rounded-xl border p-5"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          <h2 className="text-base font-semibold">Status Split</h2>
          <div className="mt-4 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={statusChartData} dataKey="value" nameKey="name" outerRadius={90} label>
                  {statusChartData.map((_, idx) => (
                    <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section
          className="rounded-xl border p-5"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          <h2 className="text-base font-semibold">Top Suppliers by ITC at Risk (Rs)</h2>
          <div className="mt-4 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={supplierChartData}>
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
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
      className="rounded-xl border p-4"
      style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
    >
      <div className="text-xs font-medium uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
        {label}
      </div>
      <div className={`mt-1 text-2xl font-bold ${tone}`}>{value}</div>
      <div className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
        {sub}
      </div>
    </div>
  );
}
