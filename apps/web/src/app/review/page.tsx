"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ColumnDef,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  SortingState,
  useReactTable,
} from "@tanstack/react-table";
import { RoleNotice } from "@/components/RoleNotice";
import { StatusChip } from "@/components/StatusChip";
import { useAuth } from "@/hooks/useAuth";
import { apiFetch } from "@/lib/api";
import { DiscrepancyItem } from "@/lib/types";

export default function ReviewQueuePage() {
  const router = useRouter();
  const { user } = useAuth();
  const isViewer = user?.role === "viewer";
  const [reconId, setReconId] = useState<number | null>(null);
  const [items, setItems] = useState<DiscrepancyItem[]>([]);
  const [typeFilter, setTypeFilter] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<Record<number, boolean>>({});
  const [sorting, setSorting] = useState<SortingState>([]);
  const [activeIndex, setActiveIndex] = useState(0);
  const [statusMsg, setStatusMsg] = useState("");

  const loadItems = useCallback(async (rId: number) => {
    const params = new URLSearchParams({ page_size: "100" });
    if (typeFilter) params.set("type", typeFilter);
    if (stateFilter) params.set("state", stateFilter);
    if (search.trim()) params.set("search", search.trim());
    const res = await apiFetch<{ items: DiscrepancyItem[] }>(
      `/reconciliations/${rId}/items?${params.toString()}`
    );
    setItems(res.items);
  }, [typeFilter, stateFilter, search]);

  useEffect(() => {
    void apiFetch<Array<{ id: number }>>("/reconciliations")
      .then((list) => {
        if (list.length > 0) {
          setReconId(list[0].id);
          return loadItems(list[0].id);
        }
      })
      .catch(() => {});
  }, [loadItems]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (["INPUT", "SELECT", "TEXTAREA"].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === "j") {
        setActiveIndex((prev) => Math.min(items.length - 1, prev + 1));
      } else if (e.key === "k") {
        setActiveIndex((prev) => Math.max(0, prev - 1));
      } else if (e.key === "Enter" && items[activeIndex]) {
        router.push(`/items/${items[activeIndex].id}`);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [items, activeIndex, router]);

  const bulkApproveSafe = async () => {
    const safeIds = items
      .filter((i) => i.type === "rounding" && i.state !== "resolved")
      .map((i) => i.id);
    const chosenIds = Object.entries(selectedIds)
      .filter(([, v]) => v)
      .map(([k]) => Number(k));
    const targetIds = chosenIds.length > 0 ? chosenIds : safeIds;
    if (targetIds.length === 0) return;

    try {
      await apiFetch("/items/bulk-decision", {
        method: "POST",
        body: JSON.stringify({ item_ids: targetIds, action: "approve" }),
      });
      setStatusMsg(`Bulk approved ${targetIds.length} item(s).`);
      setSelectedIds({});
      if (reconId) await loadItems(reconId);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Bulk approve failed");
    }
  };

  const columns = useMemo<ColumnDef<DiscrepancyItem>[]>(
    () => [
      {
        id: "select",
        header: "Select",
        cell: ({ row }) => (
          <input
            type="checkbox"
            className="h-4 w-4 accent-teal-700"
            aria-label={`Select item ${row.original.id}`}
            checked={Boolean(selectedIds[row.original.id])}
            onChange={(e) =>
              setSelectedIds((prev) => ({ ...prev, [row.original.id]: e.target.checked }))
            }
          />
        ),
      },
      {
        accessorKey: "supplier_name",
        header: "Supplier",
        cell: ({ row }) => (
          <div>
            <div className="font-semibold text-[15px]">{row.original.supplier_name}</div>
            <div className="text-sm font-mono" style={{ color: "var(--text-secondary)" }}>
              {row.original.supplier_gstin}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "book_inv_no",
        header: "Invoice (Books / 2B)",
        cell: ({ row }) => (
          <span className="font-mono text-sm">
            {row.original.book_inv_no || "—"} / {row.original.gstr2b_inv_no || "—"}
          </span>
        ),
      },
      {
        accessorKey: "type",
        header: "Flag Type",
        cell: ({ row }) => <StatusChip value={row.original.type} />,
      },
      {
        accessorKey: "amount_at_risk",
        header: "ITC at Risk",
        cell: ({ row }) => (
          <span className="font-semibold text-[15px]">
            Rs {Number(row.original.amount_at_risk).toLocaleString("en-IN")}
          </span>
        ),
      },
      {
        accessorKey: "confidence",
        header: "Confidence",
        cell: ({ row }) => (
          <span className="text-[15px]">{Math.round(row.original.confidence * 100)}%</span>
        ),
      },
      {
        accessorKey: "state",
        header: "State",
        cell: ({ row }) => <StatusChip value={row.original.state} />,
      },
      {
        id: "actions",
        header: "Review",
        cell: ({ row }) => (
          <Link
            href={`/items/${row.original.id}`}
            className="inline-flex items-center rounded-md bg-teal-700 px-3.5 py-1.5 text-sm font-semibold text-white hover:bg-teal-800"
          >
            Inspect
          </Link>
        ),
      },
    ],
    [selectedIds]
  );

  const table = useReactTable({
    data: items,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold">Review Queue</h1>
          <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
            Tip: Use j / k keys to move rows and Enter to open Invoice Detail.
          </p>
        </div>

        <button
          type="button"
          disabled={isViewer}
          onClick={() => void bulkApproveSafe()}
          className="rounded-md bg-teal-700 px-4 py-2.5 text-sm sm:text-base font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
        >
          Bulk Approve Selected / Tolerance Matches
        </button>
      </div>

      <RoleNotice actionLabel="Bulk approving items" />

      {statusMsg && (
        <div
          role="status"
          className="rounded-md bg-emerald-50 px-4 py-2.5 text-sm font-medium text-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200"
        >
          {statusMsg}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <label className="sr-only" htmlFor="queue-search">Search supplier or invoice</label>
        <input
          id="queue-search"
          type="search"
          placeholder="Search GSTIN, supplier, invoice..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="rounded-md border px-3.5 py-2 text-sm sm:text-base min-w-[280px]"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        />

        <select
          aria-label="Filter by discrepancy type"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-md border px-3.5 py-2 text-sm sm:text-base"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        >
          <option value="">All types</option>
          <option value="tax_split_mismatch">Tax split mismatch</option>
          <option value="missing_in_2b">Missing in 2B</option>
          <option value="probable_gstin_typo">Probable GSTIN typo</option>
          <option value="invoice_format">Invoice format</option>
          <option value="rounding">Rounding (tolerance)</option>
          <option value="period_mismatch">Period mismatch</option>
          <option value="duplicate">Duplicate</option>
          <option value="missing_in_books">Missing in books</option>
        </select>

        <select
          aria-label="Filter by state"
          value={stateFilter}
          onChange={(e) => setStateFilter(e.target.value)}
          className="rounded-md border px-3.5 py-2 text-sm sm:text-base"
          style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-surface)" }}
        >
          <option value="">All states</option>
          <option value="open">Open</option>
          <option value="needs_review">Needs review</option>
          <option value="awaiting_vendor">Awaiting vendor</option>
          <option value="resolved">Resolved</option>
        </select>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-labelledby="review-queue-caption"
        className="table-wrapper rounded-xl border"
        style={{ backgroundColor: "var(--bg-surface)", borderColor: "var(--border-color)" }}
      >
        <table className="w-full border-collapse text-left text-sm sm:text-[15px]">
          <caption id="review-queue-caption" className="visually-hidden">
            Discrepancy review queue
          </caption>
          <thead
            className="border-b"
            style={{ borderColor: "var(--border-color)", backgroundColor: "var(--bg-muted)" }}
          >
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((header) => (
                  <th key={header.id} scope="col" className="px-4 py-3 font-semibold text-sm">
                    {header.column.getCanSort() ? (
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className="inline-flex items-center gap-1 hover:underline"
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                      </button>
                    ) : (
                      flexRender(header.column.columnDef.header, header.getContext())
                    )}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row, idx) => (
              <tr
                key={row.id}
                className={`border-b ${idx === activeIndex ? "bg-teal-50/70 dark:bg-teal-950/40" : ""}`}
                style={{ borderColor: "var(--border-color)" }}
              >
                {row.getVisibleCells().map((cell) => (
                  <td key={cell.id} className="px-4 py-3">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
