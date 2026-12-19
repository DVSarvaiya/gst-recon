"use client";

import React, { useEffect, useState } from "react";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";

export default function ReportsPage() {
  const [reconId, setReconId] = useState<number | null>(null);
  const [period, setPeriod] = useState("");

  useEffect(() => {
    void apiFetch<Array<{ id: number; period: string }>>("/reconciliations")
      .then((list) => {
        if (list.length > 0) {
          setReconId(list[0].id);
          setPeriod(list[0].period);
        }
      })
      .catch(() => {});
  }, []);

  const download = async (format: "xlsx" | "pdf") => {
    if (!reconId) return;
    const token = getStoredToken();
    const res = await fetch(`${getApiBaseUrl()}/reconciliations/${reconId}/export?format=${format}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = format === "xlsx" ? `gst_recon_${period}.xlsx` : `itc_summary_${period}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold">Audit Trail &amp; Filing Reports</h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Export audit-ready reconciliation workbooks (Excel with decision log) and ITC summary PDFs.
        </p>
      </div>

      <div
        className="grid gap-4 sm:grid-cols-2 rounded-xl border p-6"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <button
          type="button"
          disabled={!reconId}
          onClick={() => void download("xlsx")}
          className="rounded-lg bg-teal-700 px-5 py-3.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
        >
          Download Reconciliation Workbook (.xlsx)
        </button>

        <button
          type="button"
          disabled={!reconId}
          onClick={() => void download("pdf")}
          className="rounded-lg border px-5 py-3.5 text-sm sm:text-base font-semibold hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
          style={{ borderColor: "var(--border-color)" }}
        >
          Download ITC Summary (.pdf)
        </button>
      </div>
    </div>
  );
}
