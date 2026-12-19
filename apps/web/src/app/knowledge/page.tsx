"use client";

import React, { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { KnowledgeDoc } from "@/lib/types";

export default function KnowledgeBasePage() {
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const res = await apiFetch<KnowledgeDoc[]>("/knowledge/docs");
    setDocs(res);
  }, []);

  useEffect(() => {
    void load().catch(() => {});
  }, [load]);

  const uploadSop = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file || !title.trim()) return;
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
  };

  const removeDoc = async (id: number) => {
    await apiFetch(`/knowledge/docs/${id}`, { method: "DELETE" });
    await load();
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold">Knowledge Base (GST Rules &amp; Client SOPs)</h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Client SOPs are chunked and scoped strictly to your tenant_id.
        </p>
      </div>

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
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Q4 Vendor Hold SOP"
            className="mt-1.5 w-full rounded-md border px-3.5 py-2 text-sm sm:text-base"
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
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="mt-1.5 text-sm"
          />
        </div>
        <button
          type="submit"
          className="rounded-md bg-teal-700 px-5 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800"
        >
          Upload &amp; Index SOP
        </button>
      </form>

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
              <button
                type="button"
                onClick={() => void removeDoc(d.id)}
                className="rounded-md border border-rose-500 px-3.5 py-1.5 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40"
              >
                Delete
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
