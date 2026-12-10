export type BudgetLine = {
  account_code: string;
  account_name: string;
  project_id: string | null;
  project_name: string | null;
  project_code: string | null;
  side: "DEBIT" | "CREDIT";
  currency: string;
  amount_currency: string;
  amount: string;
  exchange_rate: string;
  rate_date: string;
  rate_reference: string;
};
export type BudgetReport = {
  scope: string;
  as_of: string;
  cash_configured: boolean;
  payables_configured: boolean;
  balance: string | null;
  increases: string | null;
  decreases: string | null;
  unpaid_total: string | null;
  projected_balance: string | null;
  projection_complete: boolean;
  unmatched_payable_lines: number;
  invoice_reconciliation_issues: number;
  history_count: number;
  activity_count: number;
  activity: {
    id: string;
    name: string;
    document_number: string;
    posted_at: string;
    accounting_date: string;
    change: string;
    status: "PAID" | "UNPAID";
    kind: "CASH" | "INVOICE";
    needs_review: boolean;
  }[];
  history: {
    id: string;
    entry_num: string;
    accounting_date: string;
    document_reference: string;
    description: string;
    change: string;
    balance_after: string;
    direction: "increase" | "decrease" | "internal";
    lines: BudgetLine[];
  }[];
  unpaid_invoices: {
    id: string;
    number: string;
    supplier_name: string;
    currency: string;
    due_date: string;
    outstanding: string;
    amount_currency: string;
    needs_review: boolean;
  }[];
};
export type BudgetAccount = {
  id: string;
  code: string;
  name: string;
  type: "ASSET" | "LIABILITY";
  kind: "CASH" | "PAYABLE" | null;
};

// Keep all financial arithmetic on the server. Format decimal strings without Number conversion.
export function formatPln(value: string | null, language: string) {
  if (value === null) return "—";
  const negative = value.startsWith("-");
  const [whole, cents = "00"] = value.replace(/^-/, "").split(".");
  const units = BigInt(whole);
  const signed = negative ? (units === 0n ? -0 : -units) : units;
  return new Intl.NumberFormat(language === "pl" ? "pl-PL" : "en-GB", {
    style: "currency",
    currency: "PLN",
  })
    .formatToParts(signed)
    .map((part) =>
      part.type === "fraction" ? cents.padEnd(2, "0").slice(0, 2) : part.value,
    )
    .join("");
}
