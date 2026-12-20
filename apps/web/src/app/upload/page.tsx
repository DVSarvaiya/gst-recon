"use client";

import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import { RoleNotice } from "@/components/RoleNotice";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch } from "@/lib/api";

interface MappingTemplate {
  id: number;
  name: string;
  source_type: string;
  column_map: Record<string, string>;
  tolerance_amount: string;
  date_window_days: number;
}

export default function UploadWizardPage() {
  const router = useRouter();
  const { user } = useAuth();
  const isViewer = user?.role === "viewer";
  const [period, setPeriod] = useState("2026-10");
  const [templates, setTemplates] = useState<MappingTemplate[]>([]);
  const [templateId, setTemplateId] = useState<string>("");
  const [booksFile, setBooksFile] = useState<File | null>(null);
  const [g2bFile, setG2bFile] = useState<File | null>(null);
  const [statusLog, setStatusLog] = useState<string[]>([]);
  const [jobError, setJobError] = useState<string>("");
  const [errors, setErrors] = useState<Array<{ row: number; field: string; message: string }>>([]);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    void apiFetch<MappingTemplate[]>("/mapping-templates")
      .then((res) => {
        setTemplates(res);
        if (res.length > 0) setTemplateId(String(res[0].id));
      })
      .catch(() => {});
  }, []);

  const uploadOne = async (file: File, type: "books" | "gstr2b"): Promise<boolean> => {
    const fd = new FormData();
    fd.append("type", type);
    fd.append("period", period);
    if (templateId && type === "books") fd.append("template_id", templateId);
    fd.append("file", file);
    const created = await apiFetch<{ id: number }>("/uploads", { method: "POST", body: fd });
    setStatusLog((prev) => [...prev, `Uploaded ${type} (${file.name}) -> queued job #${created.id}`]);

    for (let i = 0; i < 120; i++) {
      await new Promise((r) => setTimeout(r, 500));
      const st = await apiFetch<{
        status: string;
        row_count: number;
        error_report: Array<{ row: number; field: string; message: string }>;
      }>(`/uploads/${created.id}`);
      if (st.status === "done") {
        setStatusLog((prev) => [
          ...prev,
          `${type} parse done: ${st.row_count} rows (${st.error_report.length} warnings)`,
        ]);
        if (st.error_report.length) setErrors((prev) => [...prev, ...st.error_report]);
        return true;
      }
      if (st.status === "failed") {
        const msg = st.error_report?.[0]?.message || `${type} parse job failed`;
        setStatusLog((prev) => [...prev, `${type} parse failed: ${msg}`]);
        if (st.error_report.length) setErrors((prev) => [...prev, ...st.error_report]);
        setJobError(`Upload job #${created.id} (${type}) failed: ${msg}`);
        return false;
      }
    }
    setJobError(`Upload job #${created.id} (${type}) timed out while waiting for worker.`);
    return false;
  };

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunning(true);
    setErrors([]);
    setStatusLog([]);
    setJobError("");
    try {
      if (booksFile) {
        const ok = await uploadOne(booksFile, "books");
        if (!ok) return;
      }
      if (g2bFile) {
        const ok = await uploadOne(g2bFile, "gstr2b");
        if (!ok) return;
      }

      const recon = await apiFetch<{ id: number; status: string }>("/reconciliations", {
        method: "POST",
        body: JSON.stringify({
          period,
          template_id: templateId ? Number(templateId) : null,
        }),
      });
      setStatusLog((prev) => [...prev, `Reconciliation #${recon.id} ${recon.status} for ${period}...`]);

      for (let i = 0; i < 120; i++) {
        await new Promise((r) => setTimeout(r, 500));
        const summary = await apiFetch<{ status: string; error?: string | null }>(
          `/reconciliations/${recon.id}/summary`
        );
        if (summary.status === "done") {
          setStatusLog((prev) => [...prev, `Reconciliation #${recon.id} done.`]);
          router.push("/");
          return;
        }
        if (summary.status === "failed") {
          const msg = summary.error || "Worker reported reconciliation failure.";
          setStatusLog((prev) => [...prev, `Reconciliation #${recon.id} failed: ${msg}`]);
          setJobError(`Reconciliation #${recon.id} failed: ${msg}`);
          return;
        }
      }
      setJobError(`Reconciliation #${recon.id} timed out waiting for worker.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      setStatusLog((prev) => [...prev, `Error: ${msg}`]);
      setJobError(msg);
    } finally {
      setRunning(false);
    }
  };

  const selectedTemplate = templates.find((t) => String(t.id) === templateId);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl sm:text-3xl font-bold">Upload Wizard</h1>

      <RoleNotice actionLabel="Uploading files and starting reconciliations" />

      <form
        onSubmit={handleRun}
        className="space-y-5 rounded-xl border p-6"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="tax-period" className="block text-sm font-medium">
              Tax Period (YYYY-MM)
            </label>
            <input
              id="tax-period"
              type="month"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              required
              className="mt-1.5 w-full rounded-md border px-3.5 py-2 text-sm sm:text-base min-h-[44px]"
              style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
            />
          </div>

          <div>
            <label htmlFor="mapping-template" className="block text-sm font-medium">
              Column Mapping Template
            </label>
            <select
              id="mapping-template"
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
              className="mt-1.5 w-full rounded-md border px-3.5 py-2 text-sm sm:text-base min-h-[44px]"
              style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
            >
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} (Tol: Rs {t.tolerance_amount}, {t.date_window_days}d)
                </option>
              ))}
            </select>
          </div>
        </div>

        {selectedTemplate && (
          <div className="rounded-lg border p-4 text-sm" style={{ borderColor: "var(--border-color)" }}>
            <div className="font-semibold mb-2">Mapping Preview ({selectedTemplate.name})</div>
            <div className="flex flex-wrap gap-2">
              {Object.entries(selectedTemplate.column_map).map(([src, dst]) => (
                <span
                  key={src}
                  className="rounded bg-slate-100 px-2.5 py-1 text-xs sm:text-sm text-slate-800 dark:bg-slate-800 dark:text-slate-200"
                >
                  {src} → {dst}
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="books-file" className="block text-sm font-medium">
              Purchase Register (CSV / XLSX)
            </label>
            <input
              id="books-file"
              type="file"
              accept=".csv,.xlsx,.xls"
              onChange={(e) => setBooksFile(e.target.files?.[0] || null)}
              className="mt-1.5 block w-full text-sm"
            />
          </div>

          <div>
            <label htmlFor="g2b-file" className="block text-sm font-medium">
              GSTR-2B Portal File (JSON)
            </label>
            <input
              id="g2b-file"
              type="file"
              accept=".json"
              onChange={(e) => setG2bFile(e.target.files?.[0] || null)}
              className="mt-1.5 block w-full text-sm"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={running || isViewer}
          className="rounded-md bg-teal-700 px-6 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50 min-h-[44px]"
        >
          {running ? "Processing Job..." : "Upload & Run Reconciliation"}
        </button>
      </form>

      {jobError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-400 bg-rose-50 p-4 text-sm font-medium text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-200"
        >
          {jobError}
        </div>
      )}

      {statusLog.length > 0 && (
        <div
          className="rounded-xl border p-4 text-sm sm:text-base space-y-1"
          role="status"
          aria-live="polite"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          {statusLog.map((line, i) => (
            <div key={i}>{line}</div>
          ))}
        </div>
      )}

      {errors.length > 0 && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
          <div className="font-semibold mb-1">Validation Warnings ({errors.length})</div>
          <ul className="list-disc pl-5 space-y-1">
            {errors.slice(0, 10).map((e, i) => (
              <li key={i}>
                Row {e.row} ({e.field}): {e.message}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
