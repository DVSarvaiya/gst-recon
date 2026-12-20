export interface AuthUser {
  id: number;
  email: string;
  name: string;
  role: "admin" | "accountant" | "viewer";
  tenant_id: number;
  tenant_name: string;
}

export interface ReconciliationSummary {
  id: number;
  period: string;
  status: string;
  error?: string | null;
  total_books: number;
  total_2b: number;
  matched_count: number;
  discrepancy_count: number;
  pending_approvals: number;
  needs_review_count: number;
  itc_at_risk: string;
  summary: {
    matched_exact?: number;
    matched_tolerance?: number;
    carried_forward?: number;
    by_type?: Record<string, number>;
  };
  top_suppliers_at_risk: Array<{
    supplier_name: string;
    gstin: string;
    amount_at_risk: string;
    count: number;
  }>;
}

export interface DiscrepancyItem {
  id: number;
  type: string;
  state: string;
  confidence: number;
  amount_at_risk: string;
  match_id: number | null;
  carried_from_id?: number | null;
  supplier_name: string;
  supplier_gstin: string;
  book_inv_no: string | null;
  gstr2b_inv_no: string | null;
  book_total: string | null;
  gstr2b_total: string | null;
  ims_action?: "accepted" | "rejected" | "pending";
  details: Record<string, unknown>;
}

export interface InvoiceRecord {
  id: number;
  supplier_gstin: string;
  supplier_name: string;
  inv_no_raw: string;
  inv_no_norm: string;
  inv_date: string;
  taxable: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
  total: string;
  gstin_valid: boolean;
  ims_action?: "accepted" | "rejected" | "pending";
}

export interface DiagnosisPayload {
  root_cause: string;
  confidence: number;
  explanation: string;
  recommended_action: string;
  citations: string[];
}

export interface ItemDetail {
  id: number;
  reconciliation_id: number;
  period: string;
  type: string;
  state: string;
  confidence: number;
  amount_at_risk: string;
  match_id: number | null;
  carried_from_id?: number | null;
  details: Record<string, unknown>;
  book_invoice: InvoiceRecord | null;
  gstr2b_invoice: InvoiceRecord | null;
  latest_agent_run: {
    id: number;
    diagnosis: DiagnosisPayload;
    tool_calls: Array<Record<string, unknown>>;
    email_draft: string | null;
    tokens: number;
    latency_ms: number;
    model: string;
    used_fallback?: boolean;
    created_at: string;
  } | null;
  decisions: Array<{
    id: number;
    action: string;
    final_text: string | null;
    root_cause_override: string | null;
    timestamp: string;
  }>;
}

export interface VendorSummary {
  id: number;
  gstin: string;
  name: string;
  email: string | null;
  filing_history: { months_unfiled?: number; last_filed?: string };
  open_discrepancies: number;
  awaiting_vendor: number;
  amount_at_risk: string;
}

export interface KnowledgeDoc {
  id: number;
  scope: "shared" | "client_sop";
  title: string;
  source: string;
  url: string | null;
  created_at: string;
}
