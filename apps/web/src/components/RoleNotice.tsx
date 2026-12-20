"use client";

import Link from "next/link";
import React from "react";
import { useAuth } from "@/hooks/useAuth";

export function RoleNotice({
  allowedRoles = ["accountant", "admin"],
  actionLabel,
}: {
  allowedRoles?: Array<"accountant" | "admin">;
  actionLabel: string;
}) {
  const { user } = useAuth();
  if (!user) return null;
  if (allowedRoles.includes(user.role as "accountant" | "admin")) return null;

  const allowedText =
    allowedRoles.length === 1 && allowedRoles[0] === "admin"
      ? "Admin only (Implementation Admin)"
      : "Accountant or Admin (e.g. Meera Patel or Implementation Admin)";

  return (
    <div
      role="note"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <div>
        <strong>Read-only access ({user.role}):</strong> {actionLabel} is restricted to{" "}
        <strong>{allowedText}</strong>.
      </div>
      <Link
        href="/login"
        className="rounded-md bg-amber-700 px-3 py-1.5 text-xs sm:text-sm font-semibold text-white hover:bg-amber-800 whitespace-nowrap"
      >
        Switch Account
      </Link>
    </div>
  );
}
