"use client";

const COLOR_MAP: Record<string, string> = {
  matched: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  resolved: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  rounding: "bg-teal-100 text-teal-800 dark:bg-teal-900/40 dark:text-teal-300",
  matched_with_tolerance: "bg-teal-100 text-teal-800 dark:bg-teal-900/40 dark:text-teal-300",
  invoice_format: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  needs_review: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  tax_split_mismatch: "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-300",
  probable_gstin_typo: "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-300",
  period_mismatch: "bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300",
  awaiting_vendor: "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-300",
  missing_in_2b: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-300",
  missing_in_books: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-300",
  duplicate: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
  open: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-200",
};

export function StatusChip({ value }: { value: string }) {
  const cls =
    COLOR_MAP[value] ||
    "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
  const label = value.replaceAll("_", " ");
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${cls}`}
    >
      {label}
    </span>
  );
}
