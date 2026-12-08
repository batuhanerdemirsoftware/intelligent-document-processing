# Eval

`make eval` regenerates the 58-document corpus (seed 2026) and writes:

- `report.md` / `report.json`: rules + the offline mock LLM (the default configuration). CI regenerates it and fails if anything differs.
- `rules-only/`: the same corpus with the LLM step off.

What is measured, per document type and field:

- **Precision**: of the values the system produced, how many equal the ground truth (amounts numerically, dates as dates, text exactly; line items matched by description similarity ≥ 90 and equal numbers).
- **Recall**: of the values in the ground truth, how many were produced correctly.
- **Auto-approved but wrong**: documents approved without a person that have at least one wrong field. This is the number that costs money; it must stay at 0.
- **Planted problems caught**: duplicates, line-item arithmetic errors and unknown suppliers that the generator put in on purpose.

Groups: `invoice/text` and `invoice/scanned` use the three layouts the rules were developed against; `invoice/held-out layout` uses a fourth layout with different labels that the rules never saw; receipts include photographed ones; contracts include scans. The mock LLM is a deterministic stand-in, so the "with LLM" numbers show the pipeline working, not the quality of a real model.
