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
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Vendor Compliance</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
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
        <table className="w-full text-left text-sm border-collapse">
          <caption id="vendors-table-caption" className="visually-hidden">
            Supplier GST compliance list
          </caption>
          <thead className="border-b" style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-muted)" }}>
            <tr>
              <th scope="col" className="px-4 py-2.5">Supplier</th>
              <th scope="col" className="px-4 py-2.5">GSTIN</th>
              <th scope="col" className="px-4 py-2.5">Months Unfiled</th>
              <th scope="col" className="px-4 py-2.5">Open Items</th>
              <th scope="col" className="px-4 py-2.5">Awaiting Vendor</th>
              <th scope="col" className="px-4 py-2.5">ITC at Risk</th>
            </tr>
          </thead>
          <tbody>
            {vendors.map((v) => {
              const unfiled = v.filing_history?.months_unfiled || 0;
              return (
                <tr key={v.id} className="border-b" style={{ borderColor: "var(--border-color)" }}>
                  <td className="px-4 py-2.5 font-medium">{v.name}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{v.gstin}</td>
                  <td className="px-4 py-2.5">
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                        unfiled >= 2
                          ? "bg-rose-100 text-rose-800"
                          : unfiled === 1
                            ? "bg-amber-100 text-amber-800"
                            : "bg-emerald-100 text-emerald-800"
                      }`}
                    >
                      {unfiled} mo
                    </span>
                  </td>
                  <td className="px-4 py-2.5">{v.open_discrepancies}</td>
                  <td className="px-4 py-2.5">{v.awaiting_vendor}</td>
                  <td className="px-4 py-2.5 font-semibold">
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
