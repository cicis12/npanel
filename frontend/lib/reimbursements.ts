import type { RequestStatus } from "@/lib/request-updates";

export type Reimbursement = {
  id: string;
  project_id: string | null;
  project_name: string | null;
  requester_id: string;
  requester_name: string;
  title: string;
  amount: string;
  currency: string;
  status: RequestStatus;
  request_kind: "REIMBURSEMENT" | "TRANSFER";
  payout_method: "TRANSFER" | "BLIK" | null;
  destination_hint: string | null;
  evidence_kind: "INVOICE_FILE" | "KSEF";
  document_number: string;
  created_at: string;
  review_flags: string[];
};
export type ReimbursementDetails = Reimbursement & {
  description: string;
  paid_on: string | null;
  personally_paid: boolean;
  payout: {
    method: "TRANSFER" | "BLIK";
    beneficiary_name: string;
    phone: string | null;
    bank_account: string | null;
    account_format: string;
    bank_country: string | null;
    bic: string | null;
    international_details: string | null;
  } | null;
  document_date: string;
  seller_name: string;
  seller_tax_id: string | null;
  buyer_nip: string | null;
  document_gross_amount: string;
  document_currency: string;
  ksef_number: string | null;
  file_name: string | null;
  file_size: number | null;
  file_sha256: string | null;
  attachment_url: string | null;
  approval_policy: "ALL" | "ANY" | null;
};
// Display the original submitted currency, preserving all minor digits without floating-point maths.
export function reimbursementAmount(
  amount: string,
  currency: string,
  language: string,
) {
  const [whole, fraction = ""] = amount.split(".");
  const digits = fraction.replace(/0+$/, "");
  const locale = language === "pl" ? "pl-PL" : "en-GB";
  const minimum =
    new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
    }).resolvedOptions().minimumFractionDigits || 0;
  const precision = Math.max(minimum, digits.length);
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    currencyDisplay: "code",
    minimumFractionDigits: precision,
    maximumFractionDigits: precision,
  })
    .formatToParts(BigInt(whole))
    .map((part) =>
      part.type === "fraction" ? digits.padEnd(precision, "0") : part.value,
    )
    .join("");
}
