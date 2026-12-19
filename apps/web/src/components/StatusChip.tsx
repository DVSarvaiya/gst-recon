"use client";

const COLOR_MAP: Record<string, string> = {
  matched:
    "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-200",
  resolved:
    "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-200",
  rounding:
    "bg-teal-100 text-teal-900 dark:bg-teal-900/60 dark:text-teal-200",
  matched_with_tolerance:
    "bg-teal-100 text-teal-900 dark:bg-teal-900/60 dark:text-teal-200",
  invoice_format:
    "bg-amber-100 text-amber-900 dark:bg-amber-900/60 dark:text-amber-200",
  needs_review:
    "bg-amber-100 text-amber-900 dark:bg-amber-900/60 dark:text-amber-200",
  tax_split_mismatch:
    "bg-orange-100 text-orange-900 dark:bg-orange-900/60 dark:text-orange-200",
  probable_gstin_typo:
    "bg-orange-100 text-orange-900 dark:bg-orange-900/60 dark:text-orange-200",
  period_mismatch:
    "bg-purple-100 text-purple-900 dark:bg-purple-900/60 dark:text-purple-200",
  awaiting_vendor:
    "bg-sky-100 text-sky-900 dark:bg-sky-900/60 dark:text-sky-200",
  missing_in_2b:
    "bg-rose-100 text-rose-900 dark:bg-rose-900/60 dark:text-rose-200",
  missing_in_books:
    "bg-rose-100 text-rose-900 dark:bg-rose-900/60 dark:text-rose-200",
  duplicate:
    "bg-red-100 text-red-900 dark:bg-red-900/60 dark:text-red-200",
  open: "bg-slate-200 text-slate-900 dark:bg-slate-700 dark:text-slate-100",
};

export function StatusChip({ value }: { value: string }) {
  const cls =
    COLOR_MAP[value] ||
    "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-200";
  const label = value.replaceAll("_", " ");
  return (
    <span
      className={`inline-flex items-center rounded-full px-3 py-1 text-xs sm:text-sm font-semibold capitalize whitespace-nowrap ${cls}`}
    >
      {label}
    </span>
  );
}
