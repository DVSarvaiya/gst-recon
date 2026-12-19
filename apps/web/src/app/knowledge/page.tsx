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
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Knowledge Base (GST Rules &amp; Client SOPs)</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
          Client SOPs are chunked and scoped strictly to your tenant_id.
        </p>
      </div>

      <form
        onSubmit={uploadSop}
        className="flex flex-wrap items-end gap-3 rounded-xl border p-4"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <div className="flex-1 min-w-[200px]">
          <label htmlFor="sop-title" className="block text-xs font-medium">SOP Title</label>
          <input
            id="sop-title"
            type="text"
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Q4 Vendor Hold SOP"
            className="mt-1 w-full rounded-md border px-3 py-1.5 text-sm"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
          />
        </div>
        <div>
          <label htmlFor="sop-file" className="block text-xs font-medium">Markdown / Text File</label>
          <input
            id="sop-file"
            type="file"
            accept=".md,.txt"
            required
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="mt-1 text-sm"
          />
        </div>
        <button
          type="submit"
          className="rounded-md bg-teal-700 px-4 py-2 text-sm font-semibold text-white"
        >
          Upload &amp; Index SOP
        </button>
      </form>

      {msg && <div role="status" className="text-sm text-emerald-700">{msg}</div>}

      <div className="space-y-2">
        {docs.map((d) => (
          <div
            key={d.id}
            className="flex items-center justify-between rounded-xl border p-4"
            style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
          >
            <div>
              <div className="font-semibold text-sm">{d.title}</div>
              <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
                Scope: {d.scope === "shared" ? "Shared Public GST Rules" : "Client Private SOP"} · Source: {d.source}
              </div>
            </div>
            {d.scope === "client_sop" && (
              <button
                type="button"
                onClick={() => void removeDoc(d.id)}
                className="rounded border border-rose-500 px-3 py-1 text-xs font-medium text-rose-600"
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
