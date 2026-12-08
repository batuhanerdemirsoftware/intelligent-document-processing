# Extraction eval (rules only)

- Documents: 58 (document type correct: 58/58)
- Auto-approved: 28; auto-approved but wrong: 0 (rate 0.0)
- All fields: precision 0.989, recall 0.901
- Planted problems caught: duplicate 2/2, line_mismatch 2/2, unknown_supplier 2/2

| Field | Precision | Recall | Correct / expected |
|---|---|---|---|
| contract.auto_renewal | 1.0 | 1.0 | 6/6 |
| contract.clauses | 1.0 | 1.0 | 17/17 |
| contract.effective_date | 1.0 | 1.0 | 6/6 |
| contract.end_date | 1.0 | 1.0 | 6/6 |
| contract.governing_law | 1.0 | 1.0 | 6/6 |
| contract.liability_cap | 1.0 | 1.0 | 5/5 |
| contract.notice_period_days | 1.0 | 1.0 | 5/5 |
| contract.party_a | 1.0 | 1.0 | 6/6 |
| contract.party_b | 1.0 | 1.0 | 6/6 |
| contract.payment_terms_days | 1.0 | 1.0 | 6/6 |
| contract.renewal_period_months | 1.0 | 1.0 | 3/3 |
| contract.title | 1.0 | 1.0 | 6/6 |
| invoice.currency | 1.0 | 1.0 | 46/46 |
| invoice.due_date | 1.0 | 0.87 | 40/46 |
| invoice.invoice_number | 1.0 | 0.87 | 40/46 |
| invoice.issue_date | 1.0 | 0.87 | 40/46 |
| invoice.line_items | 0.974 | 0.816 | 111/136 |
| invoice.subtotal | 1.0 | 0.87 | 40/46 |
| invoice.supplier_name | 1.0 | 1.0 | 46/46 |
| invoice.supplier_vat_id | 1.0 | 1.0 | 46/46 |
| invoice.tax_amount | 1.0 | 0.87 | 40/46 |
| invoice.tax_rate | 1.0 | 0.87 | 40/46 |
| invoice.total | 1.0 | 0.87 | 40/46 |
| receipt.currency | 1.0 | 1.0 | 6/6 |
| receipt.line_items | 0.8 | 0.8 | 8/10 |
| receipt.merchant_name | 0.833 | 0.833 | 5/6 |
| receipt.payment_method | 1.0 | 1.0 | 6/6 |
| receipt.receipt_date | 1.0 | 1.0 | 6/6 |
| receipt.tax_amount | 1.0 | 1.0 | 6/6 |
| receipt.total | 0.833 | 0.833 | 5/6 |

| Group | Precision | Recall |
|---|---|---|
| contract/scanned | 1.0 | 1.0 |
| contract/text | 1.0 | 1.0 |
| invoice/held-out layout | 1.0 | 0.3 |
| invoice/scanned | 1.0 | 1.0 |
| invoice/text | 1.0 | 1.0 |
| receipt/scanned | 0.889 | 0.889 |
| receipt/text | 1.0 | 1.0 |

| Document | Group | Decision | Wrong fields |
|---|---|---|---|
| inv-01 | invoice/text | auto_approved | - |
| inv-02 | invoice/text | auto_approved | - |
| inv-03 | invoice/text | auto_approved | - |
| inv-04 | invoice/text | auto_approved | - |
| inv-05 | invoice/text | auto_approved | - |
| inv-06 | invoice/text | auto_approved | - |
| inv-07 | invoice/text | auto_approved | - |
| inv-08 | invoice/text | auto_approved | - |
| inv-09 | invoice/text | auto_approved | - |
| inv-10 | invoice/text | auto_approved | - |
| inv-11 | invoice/text | auto_approved | - |
| inv-12 | invoice/text | auto_approved | - |
| inv-13 | invoice/text | auto_approved | - |
| inv-14 | invoice/text | auto_approved | - |
| inv-15 | invoice/text | auto_approved | - |
| inv-16 | invoice/text | auto_approved | - |
| inv-17 | invoice/text | auto_approved | - |
| inv-18 | invoice/text | auto_approved | - |
| inv-19 | invoice/text | auto_approved | - |
| inv-20 | invoice/text | auto_approved | - |
| inv-21 | invoice/text | auto_approved | - |
| inv-22 | invoice/text | auto_approved | - |
| inv-23 | invoice/text | auto_approved | - |
| inv-24 | invoice/text | auto_approved | - |
| inv-25 | invoice/text | needs_review | - |
| inv-26 | invoice/text | needs_review | - |
| inv-27 | invoice/text | needs_review | - |
| inv-28 | invoice/text | needs_review | - |
| inv-29 | invoice/scanned | needs_review | - |
| inv-30 | invoice/scanned | needs_review | - |
| inv-31 | invoice/scanned | auto_approved | - |
| inv-32 | invoice/scanned | needs_review | - |
| inv-33 | invoice/scanned | needs_review | - |
| inv-34 | invoice/scanned | needs_review | - |
| inv-35 | invoice/scanned | needs_review | - |
| inv-36 | invoice/scanned | needs_review | - |
| inv-37 | invoice/scanned | needs_review | - |
| inv-38 | invoice/scanned | needs_review | line_items |
| inv-39 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-40 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-41 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-42 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-43 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-44 | invoice/held-out layout | needs_review | invoice_number, issue_date, due_date, subtotal, tax_rate, tax_amount, total, line_items |
| inv-45 | invoice/scanned | needs_review | - |
| inv-46 | invoice/scanned | needs_review | - |
| rcp-01 | receipt/text | auto_approved | - |
| rcp-02 | receipt/text | auto_approved | - |
| rcp-03 | receipt/text | auto_approved | - |
| rcp-04 | receipt/scanned | needs_review | - |
| rcp-05 | receipt/scanned | needs_review | line_items |
| rcp-06 | receipt/scanned | needs_review | merchant_name, total, line_items |
| ctr-01 | contract/text | needs_review | - |
| ctr-02 | contract/text | needs_review | - |
| ctr-03 | contract/text | needs_review | - |
| ctr-04 | contract/text | needs_review | - |
| ctr-05 | contract/scanned | needs_review | - |
| ctr-06 | contract/scanned | needs_review | - |
