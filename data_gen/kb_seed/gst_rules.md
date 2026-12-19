# GST Input Tax Credit & Reconciliation Reference Guide

## Section 16(2)(aa) CGST Act — Matching with GSTR-2B
Input Tax Credit (ITC) on an inward supply can be availed by a registered recipient only if the details of the invoice or debit note have been furnished by the supplier in GSTR-1 / IFF and such details have been communicated to the recipient in Form GSTR-2B. If an invoice appears in the purchase register but is missing from GSTR-2B, provisional ITC cannot be claimed until the supplier files GSTR-1.

## Rule 36(4) CGST Rules — ITC Restriction on Missing Invoices
Under amended Rule 36(4), no Input Tax Credit can be availed in GSTR-3B unless the invoice appears in the auto-drafted GSTR-2B statement for the tax period. Invoices missing from GSTR-2B must be followed up with the supplier and deferred to the period in which they reflect in GSTR-2B.

## Section 10 & 12 IGST Act — Place of Supply & Tax Split (IGST vs CGST+SGST)
When the location of the supplier and the place of supply are in different states, IGST applies. When both are in the same state, CGST and SGST apply in equal halves. If a supplier charges IGST in GSTR-1/2B while the recipient booked CGST+SGST (or vice versa), the recipient must verify the place of supply on the tax invoice and either correct the tax head in books or ask the supplier to issue an amendment.

## Section 34 & Rule 46 — Invoice Numbering and Format Differences
A tax invoice under Rule 46 must carry a consecutive serial number not exceeding 16 characters. Minor formatting variations between a vendor's ERP and the recipient's books (such as slashes, hyphens, or leading zeros) do not invalidate ITC provided the supplier GSTIN, invoice date, taxable value, and tax amounts reconcile cleanly.

## Section 39 & GSTR-1 Amendment — Supplier GSTIN Typo
If a supplier enters an incorrect recipient GSTIN in GSTR-1, or if the recipient's purchase register contains a typographical error in the supplier GSTIN (15-character format with mod-36 checksum), the credit will not link automatically. Verify the original tax invoice PDF: if books have a typo, correct the purchase register; if the supplier misreported, request a B2B amendment in the next GSTR-1.

## Circular 183/15/2022-GST — Rounding & Minor Value Differences
Minor rounding differences (typically up to Re 1 to Rs 5) between taxable value or invoice total caused by line-item versus invoice-level tax rounding are reconciled within configured accounting tolerance. ITC claimed cannot exceed the tax actually reflected in GSTR-2B.

## Section 16(4) CGST Act — Period Mismatch & Time Limit
Invoices omitted or recorded in an adjacent accounting period appear as period mismatches when the invoice date falls outside the current GSTR-2B window. ITC for any financial year must be claimed before 30th November following the end of the financial year or furnishing of annual return, whichever is earlier.

## Section 17(5) & Duplicate Entries
Duplicate booking of the same supplier invoice in the purchase register leads to double-claiming ITC, which attracts interest and penalty under Section 50. Always verify voucher references and reverse any duplicate purchase entry before filing GSTR-3B.
