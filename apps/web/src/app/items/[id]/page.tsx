"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";
import { RoleNotice } from "@/components/RoleNotice";
import { StatusChip } from "@/components/StatusChip";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { DiagnosisPayload, ItemDetail } from "@/lib/types";

export default function InvoiceDetailPage() {
  const params = useParams<{ id: string }>();
  const itemId = params.id;
  const { user } = useAuth();
  const isViewer = user?.role === "viewer";

  const [item, setItem] = useState<ItemDetail | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [toolCalls, setToolCalls] = useState<Array<Record<string, unknown>>>([]);
  const [diagnosis, setDiagnosis] = useState<DiagnosisPayload | null>(null);
  const [citations, setCitations] = useState<Array<{ source: string; section: string; excerpt: string }>>([]);
  const [emailDraft, setEmailDraft] = useState("");
  const [usedFallback, setUsedFallback] = useState(false);
  const [imsAction, setImsAction] = useState<"accepted" | "rejected" | "pending">("pending");
  const [actionStatus, setActionStatus] = useState("");

  const loadItem = useCallback(async () => {
    const data = await apiFetch<ItemDetail>(`/items/${itemId}`);
    setItem(data);
    setImsAction(
      data.gstr2b_invoice?.ims_action || data.book_invoice?.ims_action || "pending"
    );
    if (data.latest_agent_run) {
      setDiagnosis(data.latest_agent_run.diagnosis);
      setToolCalls(data.latest_agent_run.tool_calls);
      setEmailDraft(data.latest_agent_run.email_draft || "");
      setUsedFallback(Boolean(data.latest_agent_run.used_fallback));
    }
  }, [itemId]);

  useEffect(() => {
    void loadItem();
  }, [loadItem]);

  const runAnalysis = async () => {
    setStreaming(true);
    setActionStatus("");
    setToolCalls([]);
    try {
      const token = getStoredToken();
      const res = await fetch(`${getApiBaseUrl()}/items/${itemId}/analyze`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok || !res.body) {
        const errText = await res.text();
        let detail = `Analyze failed (${res.status})`;
        try {
          const parsed = JSON.parse(errText) as { detail?: string };
          if (parsed?.detail) detail = parsed.detail;
        } catch {
          if (errText) detail = errText;
        }
        throw new Error(detail);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "message";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (line.startsWith("event:")) {
            currentEvent = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            const raw = line.slice(5).trim();
            if (!raw) continue;
            const parsed = JSON.parse(raw);
            if (currentEvent === "tool_call") {
              setToolCalls((prev) => [...prev, parsed]);
            } else if (currentEvent === "diagnosis") {
              setDiagnosis(parsed as DiagnosisPayload);
            } else if (currentEvent === "citations") {
              setCitations(parsed);
            } else if (currentEvent === "email_draft") {
              setEmailDraft(parsed.email_draft || "");
            } else if (currentEvent === "done") {
              setUsedFallback(Boolean(parsed.used_fallback));
              setActionStatus("AI analysis complete — waiting for accountant decision.");
            }
          }
        }
      }
      await loadItem();
    } catch (err) {
      setActionStatus(err instanceof Error ? err.message : "SSE stream failed");
    } finally {
      setStreaming(false);
    }
  };

  const submitDecision = async (action: "approve" | "edit" | "reject") => {
    try {
      await apiFetch(`/items/${itemId}/decision`, {
        method: "POST",
        body: JSON.stringify({ action, final_text: emailDraft }),
      });
      setActionStatus(`Decision saved: ${action}`);
      await loadItem();
    } catch (err) {
      setActionStatus(err instanceof Error ? err.message : "Failed to save decision");
    }
  };

  const updateIms = async (nextAction: "accepted" | "rejected" | "pending") => {
    setImsAction(nextAction);
    try {
      await apiFetch(`/items/${itemId}/ims`, {
        method: "POST",
        body: JSON.stringify({ ims_action: nextAction }),
      });
      setActionStatus(`IMS action updated to ${nextAction}.`);
      await loadItem();
    } catch (err) {
      setActionStatus(err instanceof Error ? err.message : "Failed to update IMS action");
    }
  };

  if (!item) {
    return <div className="py-8 text-base">Loading invoice detail...</div>;
  }

  const b = item.book_invoice;
  const g = item.gstr2b_invoice;

  const isInvFormatOnly =
    Boolean(b?.inv_no_raw && g?.inv_no_raw) &&
    b?.inv_no_raw !== g?.inv_no_raw &&
    (b?.inv_no_norm === g?.inv_no_norm || item.type === "invoice_format");

  const comparisonRows = [
    { label: "Supplier GSTIN", book: b?.supplier_gstin, g2b: g?.supplier_gstin, kind: "value" },
    {
      label: "Invoice No.",
      book: b?.inv_no_raw,
      g2b: g?.inv_no_raw,
      kind: isInvFormatOnly ? "format" : "value",
    },
    { label: "Invoice Date", book: b?.inv_date, g2b: g?.inv_date, kind: "value" },
    { label: "Taxable Value", book: b?.taxable, g2b: g?.taxable, kind: "value" },
    { label: "IGST", book: b?.igst, g2b: g?.igst, kind: "value" },
    {
      label: "CGST + SGST",
      book: b ? (Number(b.cgst) + Number(b.sgst)).toFixed(2) : undefined,
      g2b: g ? (Number(g.cgst) + Number(g.sgst)).toFixed(2) : undefined,
      kind: "value",
    },
    { label: "Total", book: b?.total, g2b: g?.total, kind: "value" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link href="/review" className="text-sm font-medium text-teal-700 hover:underline dark:text-teal-400">
            ← Back to Review Queue
          </Link>
          <h1 className="mt-1 text-2xl sm:text-3xl font-bold">
            Invoice {b?.inv_no_raw || g?.inv_no_raw} · {b?.supplier_name || g?.supplier_name}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusChip value={item.type} />
          <StatusChip value={item.state} />
          {item.carried_from_id && (
            <span className="rounded-full bg-indigo-100 px-3 py-1 text-xs font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
              Carried forward #{item.carried_from_id}
            </span>
          )}
        </div>
      </div>

      <RoleNotice actionLabel="Running AI analysis and approving/editing/rejecting decisions" />

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Left: Side-by-side comparison + Activity */}
        <div className="space-y-5">
          <section
            className="rounded-xl border p-6"
            style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
          >
            <h2 className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
              Side-by-Side Comparison
            </h2>

            <div className="table-wrapper mt-4">
              <table className="w-full text-sm sm:text-[15px] border-collapse">
                <caption className="visually-hidden">Purchase register vs GSTR-2B fields</caption>
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--border-color)" }}>
                    <th scope="col" className="py-2.5 text-left font-semibold">Field</th>
                    <th scope="col" className="py-2.5 text-left font-semibold">Purchase Register</th>
                    <th scope="col" className="py-2.5 text-left font-semibold">GSTR-2B</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisonRows.map((r) => {
                    const differs = (r.book || "—") !== (r.g2b || "—");
                    const rowCls = !differs
                      ? ""
                      : r.kind === "format"
                        ? "bg-amber-50 text-amber-950 dark:bg-amber-950/40 dark:text-amber-100"
                        : "bg-rose-50 text-rose-950 dark:bg-rose-950/40 dark:text-rose-100";
                    return (
                      <tr key={r.label} className={`border-b ${rowCls}`} style={{ borderColor: "var(--border-color)" }}>
                        <th scope="row" className="py-2.5 pr-3 font-medium text-left">{r.label}</th>
                        <td className="py-2.5 pr-3 font-mono text-sm">{r.book || "—"}</td>
                        <td className="py-2.5 font-mono text-sm">{r.g2b || "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-3 text-sm" style={{ color: "var(--text-secondary)" }}>
              Yellow = formatting difference · Red = value or presence difference
            </p>
          </section>

          <section
            className="rounded-xl border p-6"
            style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
          >
            <h2 className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
              Activity Timeline
            </h2>
            <ul className="mt-3 space-y-2 text-sm">
              <li>• Matcher flagged as <strong>{item.type.replaceAll("_", " ")}</strong> (confidence {Math.round(item.confidence * 100)}%)</li>
              {item.latest_agent_run && (
                <li>
                  • AI analysis completed ({item.latest_agent_run.tool_calls.length} tool calls,{" "}
                  {(item.latest_agent_run.latency_ms / 1000).toFixed(2)}s,{" "}
                  {item.latest_agent_run.tokens} tokens, model: {item.latest_agent_run.model})
                </li>
              )}
              {item.decisions.map((d) => (
                <li key={d.id}>
                  • Decision: <strong>{d.action}</strong> ({new Date(d.timestamp).toLocaleString()})
                </li>
              ))}
            </ul>
          </section>
        </div>

        {/* Right: AI Analysis SSE Panel + Human Approval */}
        <section
          className="rounded-xl border p-6 space-y-4"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-secondary)" }}>
                AI Analysis (LangGraph + RAG)
              </h2>
              {usedFallback && (
                <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900 dark:bg-amber-900/60 dark:text-amber-200">
                  rule-based fallback
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => void runAnalysis()}
              disabled={streaming || isViewer}
              title={isViewer ? "Only Accountant or Admin can run AI analysis" : undefined}
              className="rounded-md bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50 min-h-[40px]"
            >
              {streaming ? "Streaming..." : diagnosis ? "Re-run Analysis" : "Run AI Analysis"}
            </button>
          </div>

          {toolCalls.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {toolCalls.map((tc, idx) => (
                <span
                  key={idx}
                  className="rounded bg-slate-100 px-2.5 py-1 text-xs sm:text-sm font-mono text-slate-800 dark:bg-slate-800 dark:text-slate-200"
                >
                  tool: {String(tc.tool || "read")}
                </span>
              ))}
            </div>
          )}

          {diagnosis ? (
            <div className="space-y-4">
              <div className="rounded-lg border border-teal-200 bg-teal-50/70 p-4 text-slate-900 dark:border-teal-800 dark:bg-teal-950/40 dark:text-slate-100">
                <div className="text-base font-semibold">
                  Likely cause: {diagnosis.root_cause.replaceAll("_", " ")} (confidence {diagnosis.confidence.toFixed(2)})
                </div>
                <p className="mt-1.5 text-sm sm:text-base">{diagnosis.explanation}</p>
              </div>

              <div>
                <h3 className="text-xs sm:text-sm font-semibold uppercase" style={{ color: "var(--text-secondary)" }}>
                  Recommended Action
                </h3>
                <p className="mt-1 text-sm sm:text-base">{diagnosis.recommended_action}</p>
              </div>

              <div>
                <h3 className="text-xs sm:text-sm font-semibold uppercase" style={{ color: "var(--text-secondary)" }}>
                  Grounded Sources
                </h3>
                <ul className="mt-1 space-y-1.5 text-sm">
                  {diagnosis.citations.map((c, idx) => (
                    <li key={idx}>• {c}</li>
                  ))}
                  {citations.map((c, idx) => (
                    <li key={`p-${idx}`} className="italic" style={{ color: "var(--text-secondary)" }}>
                      &ldquo;{c.excerpt.slice(0, 140)}...&rdquo;
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
              Click &ldquo;Run AI Analysis&rdquo; to invoke the Investigator, Policy RAG, and Communicator agents.
            </p>
          )}

          <div>
            <label htmlFor="email-draft" className="block text-xs sm:text-sm font-semibold uppercase" style={{ color: "var(--text-secondary)" }}>
              Draft Email / Internal Note (Editable — never auto-sent)
            </label>
            <textarea
              id="email-draft"
              rows={6}
              disabled={isViewer}
              value={emailDraft}
              onChange={(e) => setEmailDraft(e.target.value)}
              className="mt-1.5 w-full rounded-md border p-3 text-sm sm:text-[15px] font-mono disabled:opacity-60"
              style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="flex flex-wrap gap-2.5">
              <button
                type="button"
                disabled={isViewer}
                onClick={() => void submitDecision("approve")}
                className="rounded-md bg-emerald-700 px-4 py-2 text-sm sm:text-base font-semibold text-white hover:bg-emerald-800 disabled:opacity-50 min-h-[42px]"
              >
                Approve
              </button>
              <button
                type="button"
                disabled={isViewer}
                onClick={() => void submitDecision("edit")}
                className="rounded-md bg-amber-600 px-4 py-2 text-sm sm:text-base font-semibold text-white hover:bg-amber-700 disabled:opacity-50 min-h-[42px]"
              >
                Save Edited Draft
              </button>
              <button
                type="button"
                disabled={isViewer}
                onClick={() => void submitDecision("reject")}
                className="rounded-md border border-rose-500 px-4 py-2 text-sm sm:text-base font-semibold text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40 disabled:opacity-50 min-h-[42px]"
              >
                Reject
              </button>
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="ims-action" className="text-xs font-semibold uppercase" style={{ color: "var(--text-secondary)" }}>
                IMS Action
              </label>
              <select
                id="ims-action"
                value={imsAction}
                disabled={isViewer}
                onChange={(e) => void updateIms(e.target.value as "accepted" | "rejected" | "pending")}
                className="rounded-md border px-3 py-2 text-sm disabled:opacity-50 min-h-[42px]"
                style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
              >
                <option value="pending">Pending</option>
                <option value="accepted">Accepted</option>
                <option value="rejected">Rejected</option>
              </select>
            </div>
          </div>

          {actionStatus && (
            <div role="status" className="text-sm font-medium text-teal-700 dark:text-teal-300">
              {actionStatus}
            </div>
          )}

          <p className="text-xs sm:text-sm" style={{ color: "var(--text-secondary)" }}>
            Disclaimer: Reference material only, not tax advice; verify with a qualified professional.
          </p>
        </section>
      </div>
    </div>
  );
}
