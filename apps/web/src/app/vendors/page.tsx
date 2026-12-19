"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { VendorSummary } from "@/lib/types";

export default function VendorsPage() {
  const [vendors, setVendors] = useState<VendorSummary[]>([]);

  useEffect(() => {
    void apiFetch<VendorSummary[]>("/vendors")
      .then(setVendors)
      .catch(() => {});
  }, []);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold">Vendor Compliance</h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--text-secondary)" }}>
          Per-supplier unfiled months, open discrepancies, and ITC at risk.
        </p>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-labelledby="vendors-table-caption"
        className="table-wrapper rounded-xl border"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <table className="w-full text-left text-sm sm:text-[15px] border-collapse">
          <caption id="vendors-table-caption" className="visually-hidden">
            Supplier GST compliance list
          </caption>
          <thead
            className="border-b"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-muted)" }}
          >
            <tr>
              <th scope="col" className="px-4 py-3 font-semibold">Supplier</th>
              <th scope="col" className="px-4 py-3 font-semibold">GSTIN</th>
              <th scope="col" className="px-4 py-3 font-semibold">Months Unfiled</th>
              <th scope="col" className="px-4 py-3 font-semibold">Open Items</th>
              <th scope="col" className="px-4 py-3 font-semibold">Awaiting Vendor</th>
              <th scope="col" className="px-4 py-3 font-semibold">ITC at Risk</th>
            </tr>
          </thead>
          <tbody>
            {vendors.map((v) => {
              const unfiled = v.filing_history?.months_unfiled || 0;
              return (
                <tr key={v.id} className="border-b" style={{ borderColor: "var(--border-color)" }}>
                  <td className="px-4 py-3 font-semibold">{v.name}</td>
                  <td className="px-4 py-3 font-mono text-sm">{v.gstin}</td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-sm font-semibold ${
                        unfiled >= 2
                          ? "bg-rose-100 text-rose-900 dark:bg-rose-900/60 dark:text-rose-200"
                          : unfiled === 1
                            ? "bg-amber-100 text-amber-900 dark:bg-amber-900/60 dark:text-amber-200"
                            : "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-200"
                      }`}
                    >
                      {unfiled} mo
                    </span>
                  </td>
                  <td className="px-4 py-3">{v.open_discrepancies}</td>
                  <td className="px-4 py-3">{v.awaiting_vendor}</td>
                  <td className="px-4 py-3 font-semibold">
                    Rs {Number(v.amount_at_risk).toLocaleString("en-IN")}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
