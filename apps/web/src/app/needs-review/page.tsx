"use client";

import React, { useCallback, useEffect, useState } from "react";
import { StatusChip } from "@/components/StatusChip";
import { apiFetch } from "@/lib/api";
import { DiscrepancyItem } from "@/lib/types";

export default function NeedsReviewPage() {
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
    await apiFetch(`/matches/${matchId}/confirm`, {
      method: "POST",
      body: JSON.stringify({ confirmed }),
    });
    setMsg(confirmed ? "Candidate match confirmed." : "Candidate match rejected.");
    if (reconId) await load(reconId);
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Needs Review (Low-Confidence Pairings)</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
          Confirm or reject uncertain fuzzy pairings before AI diagnosis runs.
        </p>
      </div>

      {msg && <div role="status" className="text-sm font-medium text-teal-700">{msg}</div>}

      {items.length === 0 ? (
        <div
          className="rounded-xl border p-8 text-center text-sm"
          style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
        >
          No low-confidence pairings waiting for confirmation.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {items.map((item) => (
            <div
              key={item.id}
              className="rounded-xl border p-5 space-y-3"
              style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
            >
              <div className="flex items-center justify-between">
                <div className="font-semibold">{item.supplier_name}</div>
                <StatusChip value={item.type} />
              </div>
              <div className="text-xs font-mono" style={{ color: "var(--text-secondary)" }}>
                GSTIN: {item.supplier_gstin} · Confidence: {Math.round(item.confidence * 100)}%
              </div>
              <div className="grid grid-cols-2 gap-3 rounded-lg p-3 text-xs" style={{ backgroundColor: "var(--bg-muted)" }}>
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
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void confirmPair(item.match_id, true)}
                  className="rounded-md bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Confirm Match
                </button>
                <button
                  type="button"
                  onClick={() => void confirmPair(item.match_id, false)}
                  className="rounded-md border border-rose-500 px-3 py-1.5 text-xs font-semibold text-rose-600"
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
