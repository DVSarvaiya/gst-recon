"use client";

import Link from "next/link";
import React, { useState } from "react";
import { getApiBaseUrl, getStoredToken } from "@/lib/api";

type ChatMode = "client_sop" | "gst_rules";

interface CitationItem {
  source: string;
  section: string;
  excerpt: string;
  score?: number;
}

interface ChatMessage {
  role: "user" | "assistant";
  mode?: ChatMode;
  text: string;
  tools?: Array<Record<string, unknown>>;
  citations?: CitationItem[];
  suggestedQuestions?: string[];
  referencedIds?: number[];
}

const SUGGESTED_BY_MODE: Record<ChatMode, string[]> = {
  client_sop: [
    "Which suppliers have not filed for two months?",
    "How much ITC is at risk and what is our match summary?",
    "What does our client SOP say about tax head corrections?",
  ],
  gst_rules: [
    "Can we claim ITC if an invoice is missing from GSTR-2B?",
    "Why does IGST versus CGST+SGST mismatch happen under GST law?",
    "What does Circular 183 say about rounding differences?",
  ],
};

function renderInline(text: string): React.ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`|(?:^|\s)_[^_]+_(?=$|\s|[.,;:!?]))/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**")) {
      return (
        <strong key={i} className="font-semibold text-slate-950 dark:text-white">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`")) {
      return (
        <code
          key={i}
          className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-xs sm:text-sm text-slate-900 dark:bg-slate-800 dark:text-teal-200"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    const italicMatch = tok.match(/^(\s*)_([^_]+)_$/);
    if (italicMatch) {
      return (
        <React.Fragment key={i}>
          {italicMatch[1]}
          <em className="text-xs sm:text-sm italic" style={{ color: "var(--text-secondary)" }}>
            {italicMatch[2]}
          </em>
        </React.Fragment>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function FormattedAnswer({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="space-y-3 leading-relaxed">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        if (lines.length === 0) return null;

        // Check if block starts with heading
        const first = lines[0].trim();
        const headingMatch = first.match(/^(#{2,3})\s+(.+)$/);
        const headingEl = headingMatch ? (
          <h3
            key={`h-${bIdx}`}
            className={
              headingMatch[1] === "##"
                ? "text-base sm:text-lg font-bold text-teal-800 dark:text-teal-300"
                : "text-sm sm:text-base font-semibold text-slate-900 dark:text-slate-100"
            }
          >
            {headingMatch[2]}
          </h3>
        ) : null;

        const bodyLines = headingMatch ? lines.slice(1) : lines;
        const listLines = bodyLines.filter((l) => l.trim().startsWith("- "));
        const otherLines = bodyLines.filter((l) => !l.trim().startsWith("- "));

        return (
          <div key={bIdx} className="space-y-1.5">
            {headingEl}
            {otherLines.map((line, lIdx) => (
              <p key={`p-${lIdx}`}>{renderInline(line.trim())}</p>
            ))}
            {listLines.length > 0 && (
              <ul className="list-disc space-y-1.5 pl-5">
                {listLines.map((li, iIdx) => (
                  <li key={`li-${iIdx}`}>{renderInline(li.trim().slice(2))}</li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

export default function AssistantPage() {
  const [mode, setMode] = useState<ChatMode>("client_sop");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const ask = async (q: string) => {
    if (!q.trim() || loading) return;
    const activeMode = mode;
    setMessages((prev) => [...prev, { role: "user", mode: activeMode, text: q }]);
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
        body: JSON.stringify({ question: q, period: "2026-10", mode: activeMode }),
      });

      if (!res.ok || !res.body) {
        const errText = await res.text();
        let detail = `Request failed (${res.status})`;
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
      const tools: Array<Record<string, unknown>> = [];
      let answerText = "";
      let citations: CitationItem[] = [];
      let suggestedQuestions: string[] = [];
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
              citations = parsed.citations || [];
              suggestedQuestions = parsed.suggested_questions || [];
              refIds = parsed.referenced_discrepancy_ids || [];
            }
          }
        }
      }

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          mode: activeMode,
          text: answerText,
          tools,
          citations,
          suggestedQuestions,
          referencedIds: refIds,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          mode: activeMode,
          text: err instanceof Error ? err.message : "Assistant error",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold">Reconciliation Assistant</h1>
          <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
            Switch between your client workspace/SOPs and public GST rules &amp; regulations.
          </p>
        </div>

        {/* Mode Selector (like model selector in AI chat) */}
        <div
          role="group"
          aria-label="Assistant knowledge mode"
          className="inline-flex rounded-lg border p-1"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        >
          <button
            type="button"
            onClick={() => setMode("client_sop")}
            aria-pressed={mode === "client_sop"}
            className={`rounded-md px-3.5 py-2 text-sm font-semibold transition-colors ${
              mode === "client_sop"
                ? "bg-teal-700 text-white"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
            }`}
          >
            Client Data &amp; SOPs
          </button>
          <button
            type="button"
            onClick={() => setMode("gst_rules")}
            aria-pressed={mode === "gst_rules"}
            className={`rounded-md px-3.5 py-2 text-sm font-semibold transition-colors ${
              mode === "gst_rules"
                ? "bg-teal-700 text-white"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
            }`}
          >
            GST Rules &amp; Regulations
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {SUGGESTED_BY_MODE[mode].map((sq) => (
          <button
            key={sq}
            type="button"
            onClick={() => void ask(sq)}
            className="rounded-full border px-4 py-2 text-sm font-medium hover:border-teal-600"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
          >
            {sq}
          </button>
        ))}
      </div>

      <div
        className="min-h-[420px] space-y-4 rounded-xl border p-5"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        {messages.length === 0 ? (
          <p className="text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
            {mode === "client_sop"
              ? "Client Data & SOPs mode: Ask about unfiled suppliers, ITC at risk, or your uploaded SOP rules."
              : "GST Rules & Regulations mode: Ask about CGST/IGST Act sections, Rule 36(4), Rule 46, or CBIC circulars."}
          </p>
        ) : (
          messages.map((m, idx) => (
            <div
              key={idx}
              className={`rounded-xl p-4 text-sm sm:text-base ${
                m.role === "user"
                  ? "ml-auto max-w-[80%] bg-teal-700 text-white"
                  : "border space-y-3"
              }`}
              style={
                m.role === "assistant"
                  ? { borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }
                  : undefined
              }
            >
              {m.role === "assistant" && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded-full bg-teal-100 px-2.5 py-0.5 text-xs font-semibold text-teal-900 dark:bg-teal-950 dark:text-teal-200">
                    {m.mode === "gst_rules" ? "GST Rules & Regulations" : "Client Data & SOPs"}
                  </span>
                  {m.tools?.map((t, i) => (
                    <span
                      key={i}
                      className="rounded bg-slate-200/80 px-2 py-0.5 font-mono text-xs text-slate-800 dark:bg-slate-800 dark:text-slate-200"
                    >
                      {String(t.tool)}
                    </span>
                  ))}
                </div>
              )}

              {m.role === "user" ? (
                <div>{m.text}</div>
              ) : (
                <FormattedAnswer text={m.text} />
              )}

              {m.role === "assistant" && m.suggestedQuestions && m.suggestedQuestions.length > 0 && (
                <div className="flex flex-col gap-2 pt-1">
                  {m.suggestedQuestions.map((sq, sIdx) => (
                    <button
                      key={sIdx}
                      type="button"
                      disabled={loading}
                      onClick={() => void ask(sq)}
                      className="rounded-lg border px-3.5 py-2.5 text-left text-sm font-medium text-teal-800 hover:border-teal-600 hover:bg-teal-50/70 dark:text-teal-200 dark:hover:bg-teal-950/40 disabled:opacity-50"
                      style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
                    >
                      → {sq}
                    </button>
                  ))}
                </div>
              )}

              {m.role === "assistant" && m.citations && m.citations.length > 0 && (
                <div
                  className="rounded-lg border p-3 text-xs sm:text-sm space-y-1.5"
                  style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
                >
                  <div className="font-semibold uppercase tracking-wide text-xs" style={{ color: "var(--text-secondary)" }}>
                    Cited Sources
                  </div>
                  <ul className="space-y-1">
                    {m.citations.map((c, cIdx) => (
                      <li key={cIdx}>
                        <span className="font-semibold">{c.source}</span> · {c.section}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {m.referencedIds && m.referencedIds.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-sm pt-1">
                  <span style={{ color: "var(--text-secondary)" }}>Related items:</span>
                  {m.referencedIds.slice(0, 6).map((id) => (
                    <Link
                      key={id}
                      href={`/items/${id}`}
                      className="rounded border px-2 py-0.5 font-mono text-xs font-semibold text-teal-700 hover:bg-teal-50 dark:text-teal-300 dark:hover:bg-teal-950/40"
                      style={{ borderColor: "var(--border-color)" }}
                    >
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
        className="flex gap-3"
      >
        <label htmlFor="assistant-input" className="sr-only">Ask a question</label>
        <input
          id="assistant-input"
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={
            mode === "client_sop"
              ? "Ask about suppliers, ITC at risk, or client SOPs..."
              : "Ask about CGST Act, Rule 36(4), IGST tax split, or Circular 183..."
          }
          className="flex-1 rounded-md border px-4 py-2.5 text-sm sm:text-base"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        />
        <button
          type="submit"
          disabled={loading}
          className="rounded-md bg-teal-700 px-5 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
        >
          {loading ? "Thinking..." : "Send"}
        </button>
      </form>
    </div>
  );
}
