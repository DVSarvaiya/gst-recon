import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/hooks/useAuth";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "GST Invoice Reconciliation Platform",
  description: "Multi-tenant GST reconciliation with deterministic matching and LangGraph AI diagnostics",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        <AuthProvider>
          <AppShell>{children}</AppShell>
        </AuthProvider>
      </body>
    </html>
  );
}
