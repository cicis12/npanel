"use client";
import type { ReactNode } from "react";
import type { ReimbursementDetails } from "@/lib/reimbursements";
import { reimbursementAmount } from "@/lib/reimbursements";
import type { SignatureRequestDetails } from "@/lib/signatures";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/icon";

export type FullRequest = ReimbursementDetails | SignatureRequestDetails;
function Value({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-1 whitespace-pre-wrap break-words text-sm">
        {children || "—"}
      </dd>
    </div>
  );
}
function Section({
  number,
  title,
  children,
}: {
  number: number;
  title: string;
  children: ReactNode;
}) {
  return (
    <Card>
      <div className="mb-5 flex items-center gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-nav-selected text-sm font-semibold text-nav-selected-foreground">
          {number}
        </span>
        <h3 className="text-lg font-medium">{title}</h3>
      </div>
      <dl className="grid gap-5 sm:grid-cols-2">{children}</dl>
    </Card>
  );
}
export function RequestSummary({
  request,
  language,
  t,
}: {
  request: FullRequest;
  language: string;
  t: (key: string) => string;
}) {
  const financial = "amount" in request;
  const refund = financial && request.request_kind === "REIMBURSEMENT";
  const money = (amount: string, currency: string) =>
    reimbursementAmount(amount, currency, language);
  return (
    <div className="space-y-5" role="region" aria-label={t("completeRequest")}>
      <Section
        number={1}
        title={t(financial ? "reimbursementPurpose" : "signatureTitle")}
      >
        <Value label={t(financial ? "reimbursementTitle" : "signatureTitle")}>
          {request.title}
        </Value>
        <Value label={t("messageProject")}>
          {request.project_name || t("generalBudget")}
        </Value>
        <Value label={t("requestSubmittedBy")}>{request.requester_name}</Value>
        <Value
          label={t(
            financial ? "reimbursementDescription" : "signatureDescription",
          )}
        >
          {request.description}
        </Value>
      </Section>
      {financial && (
        <Section number={2} title={t("reimbursementAmount")}>
          <Value label={t(refund ? "claimedAmount" : "transferAmount")}>
            {money(request.amount, request.currency)}
          </Value>
          <Value label={t("currency")}>{request.currency}</Value>
          {refund && (
            <>
              <Value label={t("personallyPaidOn")}>{request.paid_on}</Value>
              <Value label={t("personallyPaidDeclaration")}>
                {t(request.personally_paid ? "confirmed" : "notConfirmed")}
              </Value>
            </>
          )}
        </Section>
      )}
      {refund && request.payout && (
        <Section number={3} title={t("reimbursementDestination")}>
          <Value label={t("repaymentMethod")}>
            {t(request.payout.method === "BLIK" ? "blikPhone" : "bankTransfer")}
          </Value>
          <Value label={t("beneficiaryName")}>
            {request.payout.beneficiary_name}
          </Value>
          {request.payout.method === "BLIK" ? (
            <Value label={t("blikPhoneNumber")}>{request.payout.phone}</Value>
          ) : (
            <>
              <Value label={t("accountFormat")}>
                {t(
                  request.payout.account_format === "IBAN"
                    ? "ibanOrNrb"
                    : "otherInternationalAccount",
                )}
              </Value>
              <Value label={t("bankAccountNumber")}>
                {request.payout.bank_account}
              </Value>
              <Value label={t("bankCountry")}>
                {request.payout.bank_country}
              </Value>
              <Value label="SWIFT/BIC">{request.payout.bic}</Value>
              <Value label={t("internationalInstructions")}>
                {request.payout.international_details}
              </Value>
            </>
          )}
        </Section>
      )}
      <Section
        number={financial ? (refund ? 4 : 3) : 2}
        title={t(financial ? "invoiceEvidence" : "signatureDocument")}
      >
        {financial && (
          <>
            <Value label={t("invoiceEvidence")}>
              {t(
                request.evidence_kind === "KSEF"
                  ? "invoiceInKsef"
                  : "invoiceFileOrPhoto",
              )}
            </Value>
            <Value label={t("invoiceNumber")}>{request.document_number}</Value>
            <Value label={t("invoiceIssueDate")}>{request.document_date}</Value>
            <Value label={t("invoiceSeller")}>{request.seller_name}</Value>
            <Value label={t("sellerTaxId")}>{request.seller_tax_id}</Value>
            <Value label={t("fullInvoiceGross")}>
              {money(request.document_gross_amount, request.document_currency)}
            </Value>
            {request.ksef_number && (
              <Value label={t("ksefNumberOptional")}>
                {request.ksef_number}
              </Value>
            )}
            {!!request.review_flags.length && (
              <div className="sm:col-span-2">
                <ul className="list-disc space-y-2 pl-5 text-sm text-muted-foreground">
                  {request.review_flags.map((flag) => (
                    <li key={flag}>{t(`reimbursementFlag_${flag}`)}</li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
        {request.attachment_url && (
          <div className="min-w-0 sm:col-span-2">
            <Button asChild variant="outline">
              <a href={request.attachment_url} download>
                <Icon name="description" />
                {t("downloadSignatureOriginal")}
              </a>
            </Button>
            <p className="mt-2 break-all text-xs text-muted-foreground">
              {request.file_name}
            </p>
          </div>
        )}
      </Section>
    </div>
  );
}
