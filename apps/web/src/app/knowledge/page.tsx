"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RoleNotice } from "@/components/RoleNotice";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch } from "@/lib/api";
import { KnowledgeDoc } from "@/lib/types";

export default function KnowledgeBasePage() {
  const { user } = useAuth();
  const isViewer = user?.role === "viewer";
  const isAdmin = user?.role === "admin";

  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<KnowledgeDoc[]>("/knowledge/docs");
      setDocs(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load knowledge base");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const uploadSop = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg("");
    setError("");
    if (!file || !title.trim()) return;
    try {
      const fd = new FormData();
      fd.append("title", title.trim());
      fd.append("file", file);
      const created = await apiFetch<{ chunks_indexed: number }>("/knowledge/docs", {
        method: "POST",
        body: fd,
      });
      setMsg(`Indexed "${title}" (${created.chunks_indexed} chunks) for this tenant only.`);
      setTitle("");
      setFile(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload SOP");
    }
  };

  const removeDoc = async (id: number) => {
    setMsg("");
    setError("");
    try {
      await apiFetch(`/knowledge/docs/${id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete document");
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold">Knowledge Base (GST Rules &amp; Client SOPs)</h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Client SOPs are chunked and scoped strictly to your tenant_id.
        </p>
      </div>

      <RoleNotice actionLabel="Uploading client SOPs" />

      <form
        onSubmit={uploadSop}
        className="flex flex-wrap items-end gap-4 rounded-xl border p-5"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <div className="flex-1 min-w-[240px]">
          <label htmlFor="sop-title" className="block text-sm font-medium">SOP Title</label>
          <input
            id="sop-title"
            type="text"
            required
            disabled={isViewer}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Q4 Vendor Hold SOP"
            className="mt-1.5 w-full rounded-md border px-3.5 py-2 text-sm sm:text-base disabled:opacity-50"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
          />
        </div>
        <div>
          <label htmlFor="sop-file" className="block text-sm font-medium">Markdown / Text File</label>
          <input
            id="sop-file"
            type="file"
            accept=".md,.txt"
            required
            disabled={isViewer}
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="mt-1.5 text-sm disabled:opacity-50"
          />
        </div>
        <button
          type="submit"
          disabled={isViewer}
          className="rounded-md bg-teal-700 px-5 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
        >
          Upload &amp; Index SOP
        </button>
      </form>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-900 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {msg && (
        <div role="status" className="text-sm font-medium text-emerald-700 dark:text-emerald-300">
          {msg}
        </div>
      )}

      <div className="space-y-3">
        {docs.map((d) => (
          <div
            key={d.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-5"
            style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
          >
            <div>
              <div className="font-semibold text-base">{d.title}</div>
              <div className="mt-0.5 text-sm" style={{ color: "var(--text-secondary)" }}>
                Scope: {d.scope === "shared" ? "Shared Public GST Rules" : "Client Private SOP"} · Source: {d.source}
              </div>
            </div>
            {d.scope === "client_sop" && (
              isAdmin ? (
                <button
                  type="button"
                  onClick={() => void removeDoc(d.id)}
                  className="rounded-md border border-rose-500 px-3.5 py-1.5 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40"
                >
                  Delete
                </button>
              ) : (
                <span className="text-xs sm:text-sm" style={{ color: "var(--text-secondary)" }}>
                  Delete: Admin only
                </span>
              )
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
