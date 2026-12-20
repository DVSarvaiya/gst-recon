"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";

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

interface ChatSessionSummary {
  id: number;
  title: string;
  mode: ChatMode;
  created_at: string;
  updated_at: string;
}

const RETENTION_OPTIONS = [
  { value: 7, label: "Every 7 days" },
  { value: 30, label: "Every 1 month (30 days)" },
  { value: 90, label: "Every 3 months (90 days)" },
  { value: 365, label: "Every 1 year" },
  { value: 0, label: "Never auto-delete" },
];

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
  const { user, ready } = useAuth();
  const [mode, setMode] = useState<ChatMode>("client_sop");
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<number | null>(null);
  const [retentionDays, setRetentionDays] = useState<number>(30);
  const [retentionNotice, setRetentionNotice] = useState<string>("");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const [pendingDelete, setPendingDelete] = useState<ChatSessionSummary | null>(null);
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
  const initialRestoreDoneRef = useRef(false);

  const storageKey = user ? `gst_recon_active_chat_${user.tenant_id}_${user.id}` : null;

  const syncSelectedSession = useCallback(
    (id: number | null, explicitNew = false) => {
      setActiveSessionId(id);
      if (typeof window === "undefined") return;
      if (storageKey) {
        if (id !== null) localStorage.setItem(storageKey, String(id));
        else if (explicitNew) localStorage.setItem(storageKey, "new");
        else localStorage.removeItem(storageKey);
      }
      const url = new URL(window.location.href);
      if (id !== null) url.searchParams.set("session", String(id));
      else url.searchParams.delete("session");
      window.history.replaceState({}, "", url.toString());
    },
    [storageKey]
  );

  const openSession = useCallback(
    async (sessionId: number) => {
      try {
        const data = await apiFetch<{
          id: number;
          mode: ChatMode;
          messages: ChatMessage[];
        }>(`/assistant/sessions/${sessionId}`);
        syncSelectedSession(data.id);
        setMode(data.mode || "client_sop");
        setMessages(data.messages);
      } catch (err) {
        setRetentionNotice(err instanceof Error ? err.message : "Failed to load chat");
      }
    },
    [syncSelectedSession]
  );

  const loadSessions = useCallback(async () => {
    try {
      const data = await apiFetch<{
        retention_days: number;
        purged_count: number;
        sessions: ChatSessionSummary[];
      }>("/assistant/sessions");
      setRetentionDays(data.retention_days);
      setSessions(data.sessions);
      return data.sessions;
    } catch {
      return [];
    }
  }, []);

  useEffect(() => {
    if (!ready || !user || initialRestoreDoneRef.current) return;
    initialRestoreDoneRef.current = true;

    void (async () => {
      const loaded = await loadSessions();
      if (loaded.length === 0) return;

      const urlParam =
        typeof window !== "undefined"
          ? new URLSearchParams(window.location.search).get("session")
          : null;
      const saved =
        urlParam || (storageKey && typeof window !== "undefined" ? localStorage.getItem(storageKey) : null);

      if (saved === "new") return;

      const savedId = saved ? Number(saved) : NaN;
      const target =
        Number.isFinite(savedId) && loaded.some((s) => s.id === savedId)
          ? savedId
          : loaded[0].id;

      await openSession(target);
    })();
  }, [ready, user, storageKey, loadSessions, openSession]);

  const startNewChat = () => {
    syncSelectedSession(null, true);
    setMessages([]);
    setQuestion("");
  };

  const requestDelete = (session: ChatSessionSummary) => {
    setPendingDelete(session);
    deleteDialogRef.current?.showModal();
  };

  const confirmDelete = async (session: ChatSessionSummary) => {
    try {
      await apiFetch(`/assistant/sessions/${session.id}`, { method: "DELETE" });
      const remaining = sessions.filter((s) => s.id !== session.id);
      setSessions(remaining);
      if (activeSessionId === session.id) {
        syncSelectedSession(null, true);
        setMessages([]);
      }
    } catch (err) {
      setRetentionNotice(err instanceof Error ? err.message : "Failed to delete chat");
    }
  };

  const onDeleteDialogClose = () => {
    const dlg = deleteDialogRef.current;
    if (!dlg) return;
    const choice = dlg.returnValue;
    dlg.returnValue = "";
    const target = pendingDelete;
    setPendingDelete(null);
    if (choice === "confirm" && target) {
      void confirmDelete(target);
    }
  };

  const updateRetention = async (days: number) => {
    setRetentionDays(days);
    try {
      const res = await apiFetch<{ retention_days: number; purged_count: number }>(
        "/assistant/settings",
        {
          method: "PUT",
          body: JSON.stringify({ retention_days: days }),
        }
      );
      const label = RETENTION_OPTIONS.find((o) => o.value === days)?.label || `${days} days`;
      setRetentionNotice(
        res.purged_count > 0
          ? `Auto-delete set to ${label} (${res.purged_count} older chat(s) removed).`
          : `Auto-delete set to ${label}.`
      );
      const remaining = await loadSessions();
      if (activeSessionId !== null && !remaining.some((s) => s.id === activeSessionId)) {
        syncSelectedSession(null, true);
        setMessages([]);
      }
    } catch (err) {
      setRetentionNotice(err instanceof Error ? err.message : "Failed to save retention setting");
    }
  };

  const ask = async (q: string) => {
    if (!q.trim() || loading) return;
    const activeMode = mode;
    const currentSessionId = activeSessionId;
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
        body: JSON.stringify({
          question: q,
          period: "2026-10",
          mode: activeMode,
          session_id: currentSessionId,
        }),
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
            if (currentEvent === "session" && parsed.session_id) {
              syncSelectedSession(Number(parsed.session_id));
            }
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
      await loadSessions();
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

  const activeSession = sessions.find((s) => s.id === activeSessionId) || null;

  return (
    <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
      {/* Native confirmation modal for deleting a chat */}
      <dialog
        ref={deleteDialogRef}
        aria-labelledby="delete-chat-title"
        onClose={onDeleteDialogClose}
        className="m-auto w-full max-w-md rounded-xl border p-6 shadow-xl"
        style={{
          backgroundColor: "var(--bg-surface)",
          borderColor: "var(--border-color)",
          color: "var(--text-primary)",
        }}
      >
        <h1 id="delete-chat-title" className="text-lg font-bold">
          Delete this conversation?
        </h1>
        <p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>
          This will permanently remove{" "}
          <strong className="text-slate-900 dark:text-white">
            &ldquo;{pendingDelete?.title}&rdquo;
          </strong>{" "}
          and all of its messages from PostgreSQL.
        </p>
        <form method="dialog" className="mt-5 flex justify-end gap-2.5">
          <button
            value="cancel"
            autoFocus
            className="rounded-md border px-4 py-2 text-sm font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
            style={{ borderColor: "var(--border-color)" }}
          >
            Cancel
          </button>
          <button
            value="confirm"
            className="rounded-md bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700"
          >
            Delete Chat
          </button>
        </form>
      </dialog>

      {/* Left Sidebar: Saved Chat History & Retention Settings */}
      <aside
        aria-label="Chat history"
        className="flex flex-col gap-4 rounded-xl border p-4 h-fit"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <button
          type="button"
          onClick={startNewChat}
          className="w-full rounded-md bg-teal-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-800"
        >
          + New Chat
        </button>

        <div className="space-y-1.5 border-b pb-4" style={{ borderColor: "var(--border-color)" }}>
          <label
            htmlFor="chat-retention"
            className="block text-xs font-semibold uppercase tracking-wide"
            style={{ color: "var(--text-secondary)" }}
          >
            Auto-delete chats
          </label>
          <select
            id="chat-retention"
            value={retentionDays}
            onChange={(e) => void updateRetention(Number(e.target.value))}
            className="w-full rounded-md border px-3 py-2 text-sm"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-page)" }}
          >
            {RETENTION_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          {retentionNotice && (
            <p role="status" className="text-xs text-teal-700 dark:text-teal-300">
              {retentionNotice}
            </p>
          )}
        </div>

        <div className="space-y-2">
          <h2
            className="text-xs font-semibold uppercase tracking-wide"
            style={{ color: "var(--text-secondary)" }}
          >
            Saved Chats ({sessions.length})
          </h2>

          {sessions.length === 0 ? (
            <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
              No saved conversations yet.
            </p>
          ) : (
            <ul className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1">
              {sessions.map((s) => {
                const isActive = s.id === activeSessionId;
                return (
                  <li
                    key={s.id}
                    className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-sm ${
                      isActive
                        ? "border-teal-600 bg-teal-50/70 dark:bg-teal-950/40"
                        : "hover:bg-slate-50 dark:hover:bg-slate-800/50"
                    }`}
                    style={!isActive ? { borderColor: "var(--border-color)" } : undefined}
                  >
                    <button
                      type="button"
                      onClick={() => void openSession(s.id)}
                      className="flex-1 text-left min-w-0"
                    >
                      <div className="truncate font-medium">{s.title}</div>
                      <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
                        {s.mode === "gst_rules" ? "GST Rules" : "Client & SOPs"} ·{" "}
                        {new Date(s.updated_at).toLocaleDateString()}
                      </div>
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete chat ${s.title}`}
                      onClick={() => requestDelete(s)}
                      className="rounded px-2 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40 shrink-0"
                    >
                      Delete
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </aside>

      {/* Right Main Chat Pane */}
      <div className="space-y-5 min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl sm:text-3xl font-bold">Reconciliation Assistant</h1>
            <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
              Saved per user in PostgreSQL. Choose a mode next to Send.
            </p>
          </div>
          {activeSession && (
            <button
              type="button"
              onClick={() => requestDelete(activeSession)}
              className="rounded-md border border-rose-500 px-3.5 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40"
            >
              Delete Current Chat
            </button>
          )}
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
          className="flex flex-wrap sm:flex-nowrap items-center gap-2.5"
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
            className="flex-1 min-w-[220px] rounded-md border px-4 py-2.5 text-sm sm:text-base"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
          />

          <label htmlFor="assistant-mode" className="sr-only">Assistant mode</label>
          <select
            id="assistant-mode"
            value={mode}
            onChange={(e) => setMode(e.target.value as ChatMode)}
            className="rounded-md border px-3 py-2.5 text-sm font-medium shrink-0"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
          >
            <option value="client_sop">Client Data &amp; SOPs</option>
            <option value="gst_rules">GST Rules &amp; Regulations</option>
          </select>

          <button
            type="submit"
            disabled={loading}
            className="rounded-md bg-teal-700 px-5 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50 shrink-0"
          >
            {loading ? "Thinking..." : "Send"}
          </button>
        </form>
      </div>
    </div>
  );
}
