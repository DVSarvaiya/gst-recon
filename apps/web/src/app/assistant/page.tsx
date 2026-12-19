"use client";

import Link from "next/link";
import React, { useState } from "react";
import { getApiBaseUrl, getStoredToken } from "@/lib/api";

interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  tools?: Array<Record<string, unknown>>;
  referencedIds?: number[];
}

const SUGGESTED_QUESTIONS = [
  "Which suppliers have not filed for two months?",
  "Why is this ITC at risk?",
  "What does our client SOP say about tax head corrections?",
];

export default function AssistantPage() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const ask = async (q: string) => {
    if (!q.trim()) return;
    setMessages((prev) => [...prev, { role: "user", text: q }]);
    setQuestion("");
    setLoading(true);

    try {
      const token = getStoredToken();
      const res = await fetch(`${getApiBaseUrl()}/assistant/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ question: q, period: "2026-10" }),
      });

      if (!res.ok || !res.body) {
        throw new Error(`Request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "message";
      const tools: Array<Record<string, unknown>> = [];
      let answerText = "";
      let refIds: number[] = [];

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
            if (currentEvent === "tool_call") tools.push(parsed);
            if (currentEvent === "answer") {
              answerText = parsed.answer || "";
              refIds = parsed.referenced_discrepancy_ids || [];
            }
          }
        }
      }

      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: answerText, tools, referencedIds: refIds },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: err instanceof Error ? err.message : "Assistant error",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <div>
        <h1 className="text-2xl font-bold">Reconciliation Assistant</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
          Powered by fixed read-only tools and per-tenant RAG (no free-form SQL).
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {SUGGESTED_QUESTIONS.map((sq) => (
          <button
            key={sq}
            type="button"
            onClick={() => void ask(sq)}
            className="rounded-full border px-3 py-1.5 text-xs hover:border-teal-600"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
          >
            {sq}
          </button>
        ))}
      </div>

      <div
        className="min-h-[340px] space-y-4 rounded-xl border p-4"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        {messages.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
            Ask a question above or select one of the suggested queries.
          </p>
        ) : (
          messages.map((m, idx) => (
            <div
              key={idx}
              className={`rounded-lg p-3 text-sm ${
                m.role === "user"
                  ? "ml-auto max-w-[80%] bg-teal-700 text-white"
                  : "border"
              }`}
              style={m.role === "assistant" ? { borderColor: "var(--border-color)" } : undefined}
            >
              {m.tools && m.tools.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1">
                  {m.tools.map((t, i) => (
                    <span key={i} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                      {String(t.tool)}
                    </span>
                  ))}
                </div>
              )}
              <div className="whitespace-pre-wrap">{m.text}</div>
              {m.referencedIds && m.referencedIds.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2 text-xs">
                  <span>Related items:</span>
                  {m.referencedIds.slice(0, 5).map((id) => (
                    <Link key={id} href={`/items/${id}`} className="text-teal-700 underline">
                      #{id}
                    </Link>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void ask(question);
        }}
        className="flex gap-2"
      >
        <label htmlFor="assistant-input" className="sr-only">Ask a question</label>
        <input
          id="assistant-input"
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about ITC at risk, unfiled suppliers, or SOP rules..."
          className="flex-1 rounded-md border px-3 py-2 text-sm"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        />
        <button
          type="submit"
          disabled={loading}
          className="rounded-md bg-teal-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          {loading ? "Thinking..." : "Send"}
        </button>
      </form>
    </div>
  );
}
