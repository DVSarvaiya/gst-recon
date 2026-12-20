"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RoleNotice } from "@/components/RoleNotice";
import { StatusChip } from "@/components/StatusChip";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch } from "@/lib/api";
import { DiscrepancyItem } from "@/lib/types";

export default function NeedsReviewPage() {
  const { user } = useAuth();
  const isViewer = user?.role === "viewer";
  const [reconId, setReconId] = useState<number | null>(null);
  const [items, setItems] = useState<DiscrepancyItem[]>([]);
  const [msg, setMsg] = useState("");

  const load = useCallback(async (rId: number) => {
    const res = await apiFetch<{ items: DiscrepancyItem[] }>(
      `/reconciliations/${rId}/items?state=needs_review&page_size=50`
    );
    setItems(res.items);
  }, []);

  useEffect(() => {
    void apiFetch<Array<{ id: number }>>("/reconciliations")
      .then((list) => {
        if (list.length > 0) {
          setReconId(list[0].id);
          return load(list[0].id);
        }
      })
      .catch(() => {});
  }, [load]);

  const confirmPair = async (matchId: number | null, confirmed: boolean) => {
    if (!matchId) return;
    try {
      await apiFetch(`/matches/${matchId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ confirmed }),
      });
      setMsg(confirmed ? "Candidate match confirmed." : "Candidate match rejected.");
      if (reconId) await load(reconId);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Failed to update match");
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold">Needs Review (Low-Confidence Pairings)</h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Confirm or reject uncertain fuzzy pairings before AI diagnosis runs.
        </p>
      </div>

      <RoleNotice actionLabel="Confirming or rejecting candidate matches" />

      {msg && (
        <div role="status" className="text-sm font-medium text-teal-700 dark:text-teal-300">
          {msg}
        </div>
      )}

      {items.length === 0 ? (
        <div
          className="rounded-xl border p-10 text-center text-base"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          No low-confidence pairings waiting for confirmation.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="rounded-xl border p-5 space-y-3"
              style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="text-base font-semibold">{item.supplier_name}</div>
                <StatusChip value={item.type} />
              </div>
              <div className="text-sm font-mono" style={{ color: "var(--text-secondary)" }}>
                GSTIN: {item.supplier_gstin} · Confidence: {Math.round(item.confidence * 100)}%
              </div>
              <div className="grid grid-cols-2 gap-3 rounded-lg p-3.5 text-sm" style={{ backgroundColor: "var(--bg-muted)" }}>
                <div>
                  <div className="font-semibold">Purchase Register</div>
                  <div>Inv: {item.book_inv_no}</div>
                  <div>Total: Rs {item.book_total}</div>
                </div>
                <div>
                  <div className="font-semibold">GSTR-2B</div>
                  <div>Inv: {item.gstr2b_inv_no}</div>
                  <div>Total: Rs {item.gstr2b_total}</div>
                </div>
              </div>
              <div className="flex gap-2.5">
                <button
                  type="button"
                  disabled={isViewer}
                  onClick={() => void confirmPair(item.match_id, true)}
                  className="rounded-md bg-emerald-700 px-3.5 py-2 text-sm font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                >
                  Confirm Match
                </button>
                <button
                  type="button"
                  disabled={isViewer}
                  onClick={() => void confirmPair(item.match_id, false)}
                  className="rounded-md border border-rose-500 px-3.5 py-2 text-sm font-semibold text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40 disabled:opacity-50"
                >
                  Not a Match
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
