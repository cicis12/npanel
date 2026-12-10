"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Project, User } from "@/lib/api";
import { api, ApiError } from "@/lib/api";
import {
  type Reimbursement,
  type ReimbursementDetails,
  reimbursementAmount,
} from "@/lib/reimbursements";
import {
  RequestMessages,
  RequestStatusBadge,
} from "@/components/request-messages";
import type { RequestReference } from "@/lib/request-updates";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Icon, ProjectIcon } from "@/components/icon";

const MAX_FILE = 20 * 1024 * 1024;
const inputClass =
  "h-12 min-w-0 w-full rounded-xl border border-outline bg-background px-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring";
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid min-w-0 gap-2 text-sm font-medium">
      {label}
      {children}
    </label>
  );
}
function Section({
  number,
  title,
  icon,
  children,
}: {
  number: number;
  title: string;
  icon: string;
  children: ReactNode;
}) {
  return (
    <Card>
      <div className="mb-6 flex items-center gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-nav-selected text-sm font-semibold text-nav-selected-foreground">
          {number}
        </span>
        <Icon name={icon} />
        <h3 className="text-lg font-medium">{title}</h3>
      </div>
      <div className="space-y-5">{children}</div>
    </Card>
  );
}

export function ReimbursementWorkspace({
  user,
  requestKind = "REIMBURSEMENT",
  scope,
  projects,
  language,
  t,
}: {
  user: User;
  requestKind?: "REIMBURSEMENT" | "TRANSFER";
  scope: string;
  projects: Project[];
  language: string;
  t: (key: string) => string;
}) {
  const transfer = requestKind === "TRANSFER";
  const [options, setOptions] = useState<Record<string, number>>({});
  const [items, setItems] = useState<Reimbursement[]>([]);
  const [details, setDetails] = useState<ReimbursementDetails | null>(null);
  const [method, setMethod] = useState("TRANSFER");
  const [format, setFormat] = useState("IBAN");
  const [evidence, setEvidence] = useState("INVOICE_FILE");
  const [currency, setCurrency] = useState("PLN");
  const [amount, setAmount] = useState("");
  const [docAmount, setDocAmount] = useState("");
  const [docCurrency, setDocCurrency] = useState("");
  const [conversation, setConversation] = useState<RequestReference | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [revision, setRevision] = useState(0);
  const [allRequests, setAllRequests] = useState(false);
  const [offset, setOffset] = useState(0);
  const nonce = useRef<string | null>(null);
  const inFlight = useRef(false);
  const financial = user.roles.some(
    (role) => role === "ADMIN" || role === "ACCOUNTANT",
  );
  const project = projects.find((item) => item.id === scope);
  const readyScope = !!project || (scope === "general" && financial);
  const scopeName = project?.name || t("generalBudget");
  const disabled = busy || !!user.preview || !Object.keys(options).length;
  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    setDetails(null);
    const query = new URLSearchParams({
      scope: allRequests && financial ? "all" : scope || "all",
      offset: String(offset),
      request_kind: requestKind,
    });
    Promise.all([
      api<{ currencies: Record<string, number> }>("/reimbursements/options"),
      api<Reimbursement[]>(`/reimbursements?${query}`),
    ])
      .then(([data, records]) => {
        if (current) {
          setOptions(data.currencies);
          setItems(records);
        }
      })
      .catch((err) => {
        if (current)
          setError(err instanceof ApiError ? err.code : "network_error");
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [scope, revision, offset, allRequests, financial, requestKind]);
  const money = (value: string, code: string) =>
    reimbursementAmount(value, code, language);
  const stamp = (value: string) =>
    new Intl.DateTimeFormat(language === "pl" ? "pl-PL" : "en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Europe/Warsaw",
    }).format(new Date(value));
  const currencies = Object.keys(options).sort((a, b) =>
    a === "PLN" ? -1 : b === "PLN" ? 1 : a.localeCompare(b),
  );
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        {project ? (
          <ProjectIcon project={project} />
        ) : (
          <Icon name="account_balance" />
        )}
        <h2 className="text-xl font-medium">
          {readyScope
            ? scopeName
            : t(transfer ? "selectTransferScope" : "selectReimbursementScope")}
        </h2>
      </div>
      {error && (
        <p
          role="alert"
          className="rounded-2xl bg-destructive/10 p-4 text-sm text-destructive"
        >
          {t(error)}
        </p>
      )}
      {saved && (
        <p
          role="status"
          className="rounded-2xl bg-accent-container p-4 text-sm text-accent-container-foreground"
        >
          {t(transfer ? "transferSubmitted" : "reimbursementSubmitted")}{" "}
          <span className="break-all font-mono text-xs">{saved}</span>
        </p>
      )}
      {loading && !Object.keys(options).length && (
        <p role="status">{t("loading")}</p>
      )}
      {!readyScope ? (
        <Card>
          {t(transfer ? "selectTransferScope" : "selectReimbursementScope")}
        </Card>
      ) : (
        <form
          className="space-y-5"
          onSubmit={async (event) => {
            event.preventDefault();
            if (inFlight.current) return;
            const form = event.currentTarget;
            const fields = new FormData(form);
            const text = (key: string) => String(fields.get(key) || "").trim();
            const decimal = (value: string) => value.replace(",", ".").trim();
            const file = fields.get("document") as File | null;
            setError("");
            setSaved("");
            if (evidence === "INVOICE_FILE" && (!file || !file.size)) {
              setError("invoice_file_required");
              return;
            }
            if (file && file.size > MAX_FILE) {
              setError("document_too_large");
              return;
            }
            nonce.current ||= crypto.randomUUID();
            const body = {
              client_token: nonce.current,
              project_id: scope === "general" ? null : scope,
              title: text("title"),
              description: text("description"),
              amount: decimal(amount),
              currency,
              request_kind: requestKind,
              ...(!transfer
                ? {
                    paid_on: text("paid_on"),
                    personally_paid: fields.has("personally_paid"),
                    payout: {
                      method,
                      beneficiary_name: text("beneficiary_name"),
                      ...(method === "BLIK"
                        ? { phone: text("phone") }
                        : {
                            account_format: format,
                            bank_account: text("bank_account"),
                            bank_country: text("bank_country") || null,
                            bic: text("bic") || null,
                            international_details:
                              text("international_details") || null,
                          }),
                    },
                  }
                : {}),
              evidence_kind: evidence,
              document_number: text("document_number"),
              document_date: text("document_date"),
              seller_name: text("seller_name"),
              seller_tax_id: text("seller_tax_id") || null,
              document_gross_amount: decimal(docAmount || amount),
              document_currency: docCurrency || currency,
              ksef_number:
                evidence === "KSEF" ? text("ksef_number") || null : null,
            };
            const data = new FormData();
            data.set("data", JSON.stringify(body));
            if (evidence === "INVOICE_FILE" && file) data.set("document", file);
            inFlight.current = true;
            setBusy(true);
            try {
              const result = await api<Reimbursement>(
                "/reimbursements",
                "POST",
                data,
              );
              form.reset();
              setAmount("");
              setDocAmount("");
              setDocCurrency("");
              setCurrency("PLN");
              setMethod("TRANSFER");
              setFormat("IBAN");
              setEvidence("INVOICE_FILE");
              nonce.current = null;
              setSaved(result.id);
              setConversation(result);
              setRevision((value) => value + 1);
              setOffset(0);
            } catch (err) {
              setError(err instanceof ApiError ? err.code : "network_error");
            } finally {
              inFlight.current = false;
              setBusy(false);
            }
          }}
        >
          <fieldset disabled={disabled} className="space-y-5">
            <Section
              number={1}
              title={t("reimbursementPurpose")}
              icon="description"
            >
              <Field label={t("reimbursementTitle")}>
                <Input name="title" required maxLength={250} />
              </Field>
              <Field label={t("reimbursementDescription")}>
                <textarea
                  name="description"
                  required
                  maxLength={5000}
                  rows={4}
                  className={inputClass + " h-auto py-3"}
                />
              </Field>
            </Section>
            <Section
              number={2}
              title={t("reimbursementAmount")}
              icon="payments"
            >
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label={t(transfer ? "transferAmount" : "claimedAmount")}>
                  <Input
                    name="amount"
                    inputMode="decimal"
                    required
                    value={amount}
                    onChange={(event) => setAmount(event.target.value)}
                    pattern="[0-9]+([.,][0-9]{1,6})?"
                  />
                </Field>
                <Field label={t("currency")}>
                  <select
                    name="currency"
                    aria-label={t("currency")}
                    className={inputClass}
                    value={currency}
                    onChange={(event) => setCurrency(event.target.value)}
                  >
                    {currencies.map((code) => (
                      <option key={code} value={code}>
                        {code}
                      </option>
                    ))}
                  </select>
                </Field>
                {!transfer && (
                  <Field label={t("personallyPaidOn")}>
                    <Input type="date" name="paid_on" required />
                  </Field>
                )}
              </div>
              {!transfer && (
                <label className="flex items-start gap-3 text-sm">
                  <input
                    className="mt-0.5 shrink-0"
                    type="checkbox"
                    name="personally_paid"
                    required
                  />
                  <span>{t("personallyPaidDeclaration")}</span>
                </label>
              )}
            </Section>
            {!transfer && (
              <Section
                number={3}
                title={t("reimbursementDestination")}
                icon="account_balance"
              >
                <div
                  role="group"
                  aria-label={t("repaymentMethod")}
                  className="grid w-full max-w-xl grid-cols-2 rounded-2xl border border-outline p-1"
                >
                  {(["TRANSFER", "BLIK"] as const).map((value) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={method === value}
                      onClick={() => setMethod(value)}
                      className={`flex min-h-12 min-w-0 items-center justify-center gap-2 rounded-xl px-3 py-2 text-sm ${method === value ? "bg-nav-selected text-nav-selected-foreground" : "hover:bg-muted"}`}
                    >
                      <Icon
                        name={value === "BLIK" ? "devices" : "account_balance"}
                      />
                      {t(value === "BLIK" ? "blikPhone" : "bankTransfer")}
                    </button>
                  ))}
                </div>
                <Field label={t("beneficiaryName")}>
                  <Input
                    name="beneficiary_name"
                    required
                    maxLength={200}
                    defaultValue={user.display_name}
                  />
                </Field>
                {method === "BLIK" ? (
                  <>
                    <Field label={t("blikPhoneNumber")}>
                      <Input
                        type="tel"
                        name="phone"
                        required
                        maxLength={30}
                        autoComplete="tel"
                        placeholder="+48 501 234 567"
                      />
                    </Field>
                    <p className="text-xs text-muted-foreground">
                      {t("blikInstructionOnly")}
                    </p>
                  </>
                ) : (
                  <>
                    <Field label={t("accountFormat")}>
                      <select
                        name="account_format"
                        aria-label={t("accountFormat")}
                        className={inputClass}
                        value={format}
                        onChange={(event) => setFormat(event.target.value)}
                      >
                        <option value="IBAN">{t("ibanOrNrb")}</option>
                        <option value="OTHER">
                          {t("otherInternationalAccount")}
                        </option>
                      </select>
                    </Field>
                    <Field label={t("bankAccountNumber")}>
                      <Input
                        name="bank_account"
                        required
                        maxLength={64}
                        autoComplete="off"
                        placeholder={format === "IBAN" ? "PL… / IBAN" : ""}
                      />
                    </Field>
                    <div className="grid gap-5 sm:grid-cols-2">
                      {format === "OTHER" && (
                        <Field label={t("bankCountry")}>
                          <Input
                            name="bank_country"
                            required
                            minLength={2}
                            maxLength={2}
                            placeholder="US"
                          />
                        </Field>
                      )}
                      <Field
                        label={t(
                          format === "OTHER" ? "requiredBic" : "optionalBic",
                        )}
                      >
                        <Input
                          name="bic"
                          required={format === "OTHER"}
                          maxLength={11}
                        />
                      </Field>
                    </div>
                    <Field label={t("internationalInstructions")}>
                      <textarea
                        name="international_details"
                        required={format === "OTHER"}
                        rows={3}
                        maxLength={1000}
                        className={inputClass + " h-auto py-3"}
                      />
                    </Field>
                  </>
                )}
              </Section>
            )}
            <Section
              number={transfer ? 3 : 4}
              title={t("invoiceEvidence")}
              icon="upload"
            >
              <div className="flex flex-wrap gap-5 text-sm">
                {(["INVOICE_FILE", "KSEF"] as const).map((value) => (
                  <label key={value} className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="evidence_kind"
                      checked={evidence === value}
                      onChange={() => setEvidence(value)}
                    />
                    {t(
                      value === "KSEF" ? "invoiceInKsef" : "invoiceFileOrPhoto",
                    )}
                  </label>
                ))}
              </div>
              {evidence === "INVOICE_FILE" ? (
                <Field label={t("uploadInvoice")}>
                  <Input
                    key="invoice-upload"
                    type="file"
                    aria-label={t("uploadInvoice")}
                    name="document"
                    required
                    className="h-auto py-3"
                  />
                  <span className="text-xs text-muted-foreground">
                    {t("invoiceUploadHint")}
                  </span>
                </Field>
              ) : (
                <p className="rounded-2xl bg-muted p-4 text-sm">
                  {t("ksefLookupHint")}
                </p>
              )}
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label={t("invoiceNumber")}>
                  <Input name="document_number" required maxLength={250} />
                </Field>
                <Field label={t("invoiceIssueDate")}>
                  <Input type="date" name="document_date" required />
                </Field>
                <Field label={t("invoiceSeller")}>
                  <Input name="seller_name" required maxLength={250} />
                </Field>
                <Field
                  label={t(
                    evidence === "KSEF" ? "sellerNip" : "sellerTaxIdOptional",
                  )}
                >
                  <Input
                    name="seller_tax_id"
                    required={evidence === "KSEF"}
                    maxLength={80}
                  />
                </Field>
                <Field label={t("fullInvoiceGross")}>
                  <Input
                    inputMode="decimal"
                    required
                    value={docAmount || amount}
                    onChange={(event) => setDocAmount(event.target.value)}
                    pattern="[0-9]+([.,][0-9]{1,6})?"
                  />
                </Field>
                <Field label={t("invoiceCurrency")}>
                  <select
                    aria-label={t("invoiceCurrency")}
                    className={inputClass}
                    value={docCurrency || currency}
                    onChange={(event) => setDocCurrency(event.target.value)}
                  >
                    {currencies.map((code) => (
                      <option key={code} value={code}>
                        {code}
                      </option>
                    ))}
                  </select>
                </Field>
                {evidence === "KSEF" && (
                  <Field label={t("ksefNumberOptional")}>
                    <Input
                      name="ksef_number"
                      maxLength={35}
                      placeholder="1234567890-20261204-0123456789AB-CD"
                    />
                  </Field>
                )}
              </div>
            </Section>
            <div className="flex flex-wrap items-center gap-4">
              <Button type="submit">
                <Icon name="check" />
                {t(
                  busy
                    ? "busy"
                    : transfer
                      ? "submitTransfer"
                      : "submitReimbursement",
                )}
              </Button>
              <p className="text-xs text-muted-foreground">
                {t("reimbursementReviewOnly")}
              </p>
            </div>
          </fieldset>
        </form>
      )}
      <Card>
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Icon name="history" />
            <h3 className="text-lg font-medium">
              {t(transfer ? "submittedTransfers" : "submittedReimbursements")}
            </h3>
          </div>
          {financial && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={allRequests}
                onChange={(event) => {
                  setAllRequests(event.target.checked);
                  setOffset(0);
                }}
              />
              {t("allReimbursementWorkspaces")}
            </label>
          )}
        </div>
        {!items.length ? (
          <p className="text-sm text-muted-foreground">
            {t(
              loading
                ? "loading"
                : transfer
                  ? "noTransfers"
                  : "noReimbursements",
            )}
          </p>
        ) : (
          <div className="divide-y divide-border">
            {items.map((item) => (
              <div
                key={item.id}
                data-request-id={item.id}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 py-4 lg:grid-cols-[minmax(0,1fr)_auto_auto]"
              >
                <div className="col-span-2 min-w-0 lg:col-span-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="break-words font-medium">{item.title}</p>
                    <RequestStatusBadge status={item.status} t={t} />
                  </div>
                  <p className="mt-1 break-words text-xs text-muted-foreground">
                    {item.project_name || t("generalBudget")} ·{" "}
                    {item.requester_name} · {stamp(item.created_at)}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {item.destination_hint}
                  </p>
                </div>
                <p className="font-medium tabular-nums">
                  {money(item.amount, item.currency)}
                </p>
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    setError("");
                    try {
                      setConversation(item);
                      setDetails(
                        await api<ReimbursementDetails>(
                          `/reimbursements/${item.id}`,
                        ),
                      );
                    } catch (err) {
                      setError(
                        err instanceof ApiError ? err.code : "network_error",
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {t("viewRequest")}
                </Button>
              </div>
            ))}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <Button
            variant="ghost"
            disabled={!offset || loading}
            onClick={() => setOffset((value) => Math.max(0, value - 50))}
          >
            {t("previous")}
          </Button>
          <Button
            variant="ghost"
            disabled={items.length < 50 || loading}
            onClick={() => setOffset((value) => value + 50)}
          >
            {t("next")}
          </Button>
        </div>
      </Card>
      {details && (
        <Card>
          <div className="mb-5 flex items-center justify-between gap-3">
            <h3 className="break-words text-lg font-medium">{details.title}</h3>
            <Button variant="ghost" onClick={() => setDetails(null)}>
              {t("closeRequest")}
            </Button>
          </div>
          <dl className="grid gap-5 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">
                {t("reimbursementDescription")}
              </dt>
              <dd className="mt-1 whitespace-pre-wrap break-words">
                {details.description}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t(transfer ? "transferAmount" : "claimedAmount")}
              </dt>
              <dd className="mt-1">
                {money(details.amount, details.currency)}
                {details.paid_on && ` · ${details.paid_on}`}
              </dd>
            </div>
            {details.payout && (
              <>
                <div>
                  <dt className="text-muted-foreground">
                    {t("beneficiaryName")}
                  </dt>
                  <dd className="mt-1 break-words">
                    {details.payout.beneficiary_name}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">
                    {t(
                      details.payout_method === "BLIK"
                        ? "blikPhoneNumber"
                        : "bankAccountNumber",
                    )}
                  </dt>
                  <dd className="mt-1 break-all font-mono">
                    {details.payout.phone || details.payout.bank_account}
                  </dd>
                </div>
                {details.payout.bic && (
                  <div>
                    <dt className="text-muted-foreground">SWIFT/BIC</dt>
                    <dd>
                      {details.payout.bic} · {details.payout.bank_country}
                    </dd>
                  </div>
                )}
                {details.payout.international_details && (
                  <div>
                    <dt className="text-muted-foreground">
                      {t("internationalInstructions")}
                    </dt>
                    <dd className="whitespace-pre-wrap break-words">
                      {details.payout.international_details}
                    </dd>
                  </div>
                )}
              </>
            )}
            <div>
              <dt className="text-muted-foreground">{t("invoiceNumber")}</dt>
              <dd className="mt-1 break-words">
                {details.document_number} · {details.document_date}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">{t("invoiceSeller")}</dt>
              <dd className="mt-1 break-words">
                {details.seller_name} · {details.seller_tax_id || "—"}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">{t("fullInvoiceGross")}</dt>
              <dd className="mt-1">
                {money(
                  details.document_gross_amount,
                  details.document_currency,
                )}
              </dd>
            </div>
            {details.ksef_number && (
              <div>
                <dt className="text-muted-foreground">
                  {t("ksefNumberOptional")}
                </dt>
                <dd className="mt-1 break-all font-mono">
                  {details.ksef_number}
                </dd>
              </div>
            )}
          </dl>
          {!!details.review_flags.length && (
            <ul className="mt-5 list-disc space-y-2 pl-5 text-sm text-muted-foreground">
              {details.review_flags.map((flag) => (
                <li key={flag}>{t(`reimbursementFlag_${flag}`)}</li>
              ))}
            </ul>
          )}
          {details.attachment_url && (
            <div className="mt-6">
              <Button asChild variant="outline">
                <a href={details.attachment_url} download>
                  {t("downloadOriginalInvoice")}
                </a>
              </Button>
              <p className="mt-2 break-all text-xs text-muted-foreground">
                {details.file_name}
              </p>
            </div>
          )}
        </Card>
      )}
      <RequestMessages
        key={conversation?.id || "none"}
        request={conversation}
        family="reimbursements"
        user={user}
        language={language}
        t={t}
        onStatus={(id, status) => {
          setItems((rows) =>
            rows.map((item) => (item.id === id ? { ...item, status } : item)),
          );
          setConversation((current) =>
            current?.id === id && current.status !== status
              ? { ...current, status }
              : current,
          );
          setDetails((current) =>
            current?.id === id && current.status !== status
              ? { ...current, status }
              : current,
          );
        }}
      />
    </div>
  );
}
