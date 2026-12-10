"use client";
import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import { api, ApiError, type User } from "@/lib/api";
import { processingChanged, type QueueItem } from "@/lib/processing";
import {
  reimbursementAmount,
  type Reimbursement,
  type ReimbursementDetails,
} from "@/lib/reimbursements";
import { RequestSummary } from "@/components/request-summary";
import { RequestMessages } from "@/components/request-messages";
import { Icon } from "@/components/icon";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card } from "@/components/ui/card";

type Account = {
  id: string;
  code: string;
  name: string;
  type: string;
  classification: string | null;
};
type Draft = {
  lines: { code: string; name: string; side: string; amount: string }[];
};
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid gap-2 text-sm">
      <span>{label}</span>
      {children}
    </label>
  );
}
function Entries({
  lines,
  t,
  language,
}: {
  lines: Draft["lines"];
  t: (key: string) => string;
  language: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr>
            <th className="p-3">{t("fiscalAccount")}</th>
            <th className="p-3">{t("debit")}</th>
            <th className="p-3">{t("credit")}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, i) => (
            <tr key={i} className="border-t border-border">
              <td className="p-3">
                {line.code} {line.name}
              </td>
              <td className="p-3">
                {line.side === "DEBIT"
                  ? reimbursementAmount(line.amount, "PLN", language)
                  : "—"}
              </td>
              <td className="p-3">
                {line.side === "CREDIT"
                  ? reimbursementAmount(line.amount, "PLN", language)
                  : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function AccountantWorkspace({
  user,
  language,
  t,
  kind,
  queueView = false,
  onManageAccounts,
}: {
  user: User;
  language: string;
  t: (key: string) => string;
  kind: "REIMBURSEMENT" | "TRANSFER";
  queueView?: boolean;
  onManageAccounts: () => void;
}) {
  const [items, setItems] = useState<Reimbursement[]>([]);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [selected, setSelected] = useState<ReimbursementDetails | null>(null);
  const [mode, setMode] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const planVersion = useRef(0);
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [selectedQueue, setSelectedQueue] = useState<string[]>([]);
  const [postConfirm, setPostConfirm] = useState<string | null>(null);
  const [settleId, setSettleId] = useState<string | null>(null);
  const [exportForm, setExportForm] = useState(false);
  const [exportUrl, setExportUrl] = useState("");
  const [exportToken, setExportToken] = useState("");
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Warsaw",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const readonly = !!user.preview;
  useEffect(() => {
    let current = true;
    setLoading(true);
    Promise.all([
      api<Reimbursement[]>(
        `/accountant/requests?kind=${kind}&offset=${offset}`,
      ),
      api<{ count: number; items: QueueItem[] }>("/accountant/queue"),
      api<{ accounts: Account[] }>("/accountant/options"),
    ])
      .then(([requests, result, options]) => {
        if (current) {
          setItems(requests);
          setQueue(result.items);
          setAccounts(options.accounts);
          setError("");
        }
      })
      .catch((e) => {
        if (current) setError(e instanceof ApiError ? e.code : "server_error");
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [kind, revision, offset]);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.code : "server_error");
    } finally {
      setBusy(false);
    }
  }
  function changed() {
    setRevision((v) => v + 1);
    processingChanged();
  }
  function reset() {
    setSelected(null);
    setMode("");
    setDraft(null);
    setPlan(null);
  }
  async function open(id: string) {
    await run(async () => {
      const detail = await api<ReimbursementDetails>(`/reimbursements/${id}`);
      setSelected(detail);
      setMode("");
      setDraft(null);
      setPlan(null);
    });
  }
  function accountSelect(name: string, type: string, classification?: string) {
    return (
      <select
        name={name}
        required
        className="h-12 w-full rounded-xl border border-outline bg-background px-3"
      >
        <option value="">{t("selectAccount")}</option>
        {accounts
          .filter(
            (a) =>
              a.type === type &&
              (!classification || a.classification === classification),
          )
          .map((a) => (
            <option key={a.id} value={a.id}>
              {a.code} · {a.name}
            </option>
          ))}
      </select>
    );
  }
  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const payment = selected?.payout || {
      method: "TRANSFER",
      beneficiary_name: data.get("beneficiary_name"),
      bank_account: data.get("bank_account"),
    };
    const body = Object.fromEntries(
      [
        "expense_account_id",
        "liability_account_id",
        "bank_account_id",
        "operation_date",
        "accounting_date",
        "due_date",
        "payment_title",
        "recipient_address",
        "source_account",
      ].map((key) => [key, data.get(key)]),
    );
    const value = {
      ...body,
      payment,
      evidence_checked: true,
      ordinary_expense: true,
    };
    const version = planVersion.current;
    await run(async () => {
      const result = await api<Draft>(
        `/accountant/requests/${selected?.id}/preview`,
        "POST",
        value,
      );
      if (version === planVersion.current) {
        setDraft(result);
        setPlan(value);
      }
    });
  }
  async function uploadEvidence(requestId: string, data: FormData) {
    const upload = new FormData();
    upload.append("document", data.get("evidence_file") as File);
    return api<{ id: string }>(
      `/accountant/requests/${requestId}/evidence`,
      "POST",
      upload,
    );
  }
  async function confirmAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      if (mode === "reject")
        await api(`/accountant/requests/${selected?.id}/reject`, "POST", {
          reason: data.get("reason"),
        });
      else {
        const entries = await Promise.all(
          ["recognition", "payment"].map(async (key) =>
            api<{ id: string }>(
              `/accountant/entries?number=${encodeURIComponent(String(data.get(key)))}`,
            ),
          ),
        );
        const evidence = await uploadEvidence(selected!.id, data);
        await api(`/accountant/requests/${selected?.id}/manual`, "POST", {
          evidence_id: evidence.id,
          recognition_entry_id: entries[0].id,
          payment_entry_id: entries[1].id,
          paid_on: data.get("paid_on"),
          accounting_date: data.get("accounting_date"),
          bank_reference: data.get("bank_reference"),
          confirmed: true,
        });
      }
      reset();
      changed();
      setSuccess("accountantSaved");
    });
  }
  const blocked =
    selected &&
    (selected.currency !== "PLN" ||
      selected.document_currency !== "PLN" ||
      selected.evidence_kind === "KSEF" ||
      selected.amount !== selected.document_gross_amount);
  return (
    <div className="space-y-5">
      {error && (
        <p
          role="alert"
          className="rounded-2xl bg-destructive/10 p-4 text-destructive"
        >
          {t(error)}
        </p>
      )}
      {success && (
        <p role="status" className="rounded-2xl bg-accent-container p-4">
          {t(success)}
        </p>
      )}
      {loading && <p role="status">{t("loading")}</p>}
      {!queueView && (
        <Button variant="outline" onClick={onManageAccounts}>
          {t("manageAccounts")}
        </Button>
      )}

      {queueView ? (
        <>
          <Card>
            <h2 className="text-xl font-medium">
              {t("accountingQueue")} ({queue.length})
            </h2>
            <p className="mt-3 text-sm leading-6 text-muted-foreground">
              {t("queueOrder")}
            </p>
          </Card>
          {queue.length === 0 && !loading && <Card>{t("queueEmpty")}</Card>}
          {queue.map((item) => (
            <Card key={item.id}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-lg font-medium">{item.request.title}</h3>
                <span>
                  {reimbursementAmount(
                    item.request.amount,
                    item.request.currency,
                    language,
                  )}
                </span>
              </div>
              <p className="mt-2 text-sm text-muted-foreground">
                {item.request.project_name || t("generalBudget")} ·{" "}
                {item.request.document_number}
              </p>
              <p className="mt-2 text-sm">
                {item.payment.beneficiary_name} ·{" "}
                {item.payment.bank_account || item.payment.phone}
              </p>
              <Entries
                lines={item.lines.map((l) => ({ ...l, name: "" }))}
                t={t}
                language={language}
              />
              <p className="my-3 text-sm">
                {item.entry_num || t("draftUnnumbered")}
              </p>
              <div className="flex flex-wrap gap-3">
                <Button variant="ghost" onClick={() => open(item.request.id)}>
                  {t("requestDetails")}
                </Button>
                {!item.posted && (
                  <Button
                    disabled={busy || readonly}
                    onClick={() => setPostConfirm(item.id)}
                  >
                    {t("postRecognition")}
                  </Button>
                )}
                {item.posted &&
                  !item.export_id &&
                  item.payment.method === "TRANSFER" && (
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={selectedQueue.includes(item.id)}
                        disabled={readonly}
                        onChange={(e) => {
                          setSelectedQueue(
                            e.target.checked
                              ? [...selectedQueue, item.id]
                              : selectedQueue.filter((id) => id !== item.id),
                          );
                          setExportForm(false);
                        }}
                      />
                      {t("selectForExport")}
                    </label>
                  )}
                {item.export_id && (
                  <Button asChild variant="outline">
                    <a href={`/api/accountant/exports/${item.export_id}`}>
                      {t("downloadSameExport")}
                    </a>
                  </Button>
                )}
                {item.posted && (
                  <Button
                    variant="outline"
                    disabled={readonly || busy}
                    onClick={() => setSettleId(item.id)}
                  >
                    {t("confirmBankPayment")}
                  </Button>
                )}
              </div>
              {item.payment.method === "BLIK" && (
                <p className="mt-4 text-sm text-muted-foreground">
                  {t("blikManualPayment")}
                </p>
              )}
              {postConfirm === item.id && (
                <form
                  className="mt-5 grid gap-4 rounded-2xl bg-nav-selected p-5"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void run(async () => {
                      await api(`/accountant/queue/${item.id}/post`, "POST", {
                        confirmed: true,
                      });
                      setPostConfirm(null);
                      changed();
                      setSuccess("accountantSaved");
                    });
                  }}
                >
                  <p>{t("permanentPostingWarning")}</p>
                  <label className="flex gap-2">
                    <input type="checkbox" required />
                    {t("confirmPosting")}
                  </label>
                  <div className="flex gap-3">
                    <Button disabled={busy || readonly}>
                      {t("postRecognition")}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setPostConfirm(null)}
                    >
                      {t("cancel")}
                    </Button>
                  </div>
                </form>
              )}
              {settleId === item.id && (
                <form
                  className="mt-5 grid gap-4 rounded-2xl bg-muted p-5"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const data = new FormData(e.currentTarget);
                    void run(async () => {
                      const evidence = await uploadEvidence(
                        item.request.id,
                        data,
                      );
                      await api(`/accountant/queue/${item.id}/settle`, "POST", {
                        paid_on: data.get("paid_on"),
                        accounting_date: data.get("accounting_date"),
                        evidence_id: evidence.id,
                        bank_reference: data.get("bank_reference"),
                        confirmed: true,
                      });
                      setSettleId(null);
                      changed();
                      setSuccess("accountantSaved");
                    });
                  }}
                >
                  <p className="text-sm leading-6">{t("settlementWarning")}</p>
                  <Field label={t("actualPaymentDate")}>
                    <Input
                      name="paid_on"
                      type="date"
                      defaultValue={today}
                      max={today}
                      required
                    />
                  </Field>
                  <Field label={t("accountingDate")}>
                    <Input
                      name="accounting_date"
                      type="date"
                      defaultValue={today}
                      max={today}
                      required
                    />
                  </Field>
                  <Field label={t("bankEvidenceFile")}>
                    <Input name="evidence_file" type="file" required />
                  </Field>
                  <Field label={t("bankEvidence")}>
                    <Input name="bank_reference" maxLength={250} required />
                  </Field>
                  <label className="flex gap-2">
                    <input type="checkbox" required />
                    {t("bankEvidenceConfirmed")}
                  </label>
                  <div className="flex gap-3">
                    <Button disabled={busy || readonly}>
                      {t("postSettlement")}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setSettleId(null)}
                    >
                      {t("cancel")}
                    </Button>
                  </div>
                </form>
              )}
            </Card>
          ))}
          {!!selectedQueue.length && (
            <Button
              disabled={busy || readonly}
              onClick={() => {
                setExportForm(true);
                setExportToken(crypto.randomUUID());
              }}
            >
              {t("generateElixir")} ({selectedQueue.length})
            </Button>
          )}
          {exportForm && (
            <Card>
              <form
                className="grid gap-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  void run(async () => {
                    const result = await api<{ url: string }>(
                      "/accountant/exports",
                      "POST",
                      {
                        client_token: exportToken,
                        queue_ids: selectedQueue,
                        payment_date: data.get("payment_date"),
                        sender_name: data.get("sender_name"),
                        sender_address: data.get("sender_address"),
                        confirmed: true,
                      },
                    );
                    setExportUrl(result.url);
                    setExportForm(false);
                    setSelectedQueue([]);
                    changed();
                  });
                }}
              >
                <h3 className="text-lg font-medium">{t("generateElixir")}</h3>
                <Field label={t("foundationSenderName")}>
                  <Input name="sender_name" maxLength={70} required />
                </Field>
                <Field label={t("senderAddress")}>
                  <Input name="sender_address" maxLength={70} required />
                </Field>
                <Field label={t("scheduledPaymentDate")}>
                  <Input
                    name="payment_date"
                    type="date"
                    defaultValue={today}
                    min={today}
                    required
                  />
                </Field>
                <label className="flex gap-2">
                  <input type="checkbox" required />
                  {t("exportNotPayment")}
                </label>
                <Button disabled={busy || readonly}>
                  {t("generateElixir")}
                </Button>
              </form>
            </Card>
          )}
          {exportUrl && (
            <Card>
              <p className="mb-4">{t("importAndPay")}</p>
              <Button asChild>
                <a href={exportUrl}>{t("downloadElixir")}</a>
              </Button>
            </Card>
          )}
        </>
      ) : (
        !selected && (
          <>
            {!loading && items.length === 0 && (
              <Card>{t("noUnprocessedRequests")}</Card>
            )}
            <div className="divide-y divide-border">
              {items.map((item) => (
                <button
                  key={item.id}
                  className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-5 text-left hover:bg-muted"
                  disabled={busy}
                  onClick={() => open(item.id)}
                >
                  <span>
                    <strong className="font-medium">{item.title}</strong>
                    <span className="mt-2 block text-sm text-muted-foreground">
                      {item.requester_name} ·{" "}
                      {item.project_name || t("generalBudget")} ·{" "}
                      {item.document_number}
                    </span>
                  </span>
                  <span>
                    {reimbursementAmount(item.amount, item.currency, language)}
                  </span>
                </button>
              ))}
            </div>
            <div className="flex justify-end gap-3">
              <Button
                variant="ghost"
                disabled={!offset || loading}
                onClick={() => setOffset(Math.max(0, offset - 50))}
              >
                {t("previous")}
              </Button>
              <Button
                variant="ghost"
                disabled={items.length < 50 || loading}
                onClick={() => setOffset(offset + 50)}
              >
                {t("next")}
              </Button>
            </div>
          </>
        )
      )}
      {selected && (
        <div className="space-y-5">
          <div className="flex items-center justify-between gap-4">
            <h2 className="text-xl font-medium">{selected.title}</h2>
            <Button
              variant="ghost"
              className="size-11 p-0"
              aria-label={t("closeMessage")}
              onClick={reset}
            >
              <Icon name="close" />
            </Button>
          </div>
          <RequestSummary request={selected} language={language} t={t} />
          <Card>
            <h3 className="text-lg font-medium">{t("ksefInvoice")}</h3>
            <p className="my-3 text-sm leading-6 text-muted-foreground">
              {t("ksefMatchingLater")}
            </p>
            <Button variant="outline" disabled>
              {t("findKsefInvoice")}
            </Button>
          </Card>
          {(!queueView || !!selected) && (
            <Card>
              <div className="flex flex-wrap gap-3">
                <Button
                  variant="destructive"
                  disabled={busy || readonly}
                  onClick={() => setMode("reject")}
                >
                  {t("accountantReject")}
                </Button>
                <Button
                  disabled={busy || readonly || !!blocked || queueView}
                  onClick={() => {
                    setMode("auto");
                    setDraft(null);
                    setPlan(null);
                  }}
                >
                  {t("automaticAccounting")}
                </Button>
                <Button
                  variant="outline"
                  disabled={busy || readonly}
                  onClick={() => setMode("manual")}
                >
                  {t("manualAccounting")}
                </Button>
              </div>
              {blocked && (
                <p className="mt-4 text-sm leading-6 text-muted-foreground">
                  {t("automaticScopeLimit")}
                </p>
              )}
              {mode === "auto" && (
                <form
                  className="mt-6 grid gap-5"
                  onSubmit={preview}
                  onChange={() => {
                    planVersion.current += 1;
                    setDraft(null);
                    setPlan(null);
                  }}
                >
                  <p className="text-sm leading-6">
                    {t("expenseTemplateExplanation")}
                  </p>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label={t("expenseAccount")}>
                      {accountSelect("expense_account_id", "EXPENSE")}
                    </Field>
                    <Field
                      label={t(
                        selected.request_kind === "REIMBURSEMENT"
                          ? "personLiabilityAccount"
                          : "supplierLiabilityAccount",
                      )}
                    >
                      {accountSelect(
                        "liability_account_id",
                        "LIABILITY",
                        "PAYABLE",
                      )}
                    </Field>
                    <Field label={t("bankLedgerAccount")}>
                      {accountSelect("bank_account_id", "ASSET", "CASH")}
                    </Field>
                    <Field label={t("sourceBankAccount")}>
                      <Input name="source_account" maxLength={34} required />
                    </Field>
                    <Field label={t("operationDate")}>
                      <Input
                        name="operation_date"
                        type="date"
                        defaultValue={selected.document_date}
                        max={today}
                        required
                      />
                    </Field>
                    <Field label={t("accountingDate")}>
                      <Input
                        name="accounting_date"
                        type="date"
                        defaultValue={selected.document_date}
                        max={today}
                        required
                      />
                    </Field>
                    <Field label={t("invoiceDueDate")}>
                      <Input
                        name="due_date"
                        type="date"
                        defaultValue={today}
                        required
                      />
                    </Field>
                    <Field label={t("paymentTitle")}>
                      <Input
                        name="payment_title"
                        defaultValue={selected.document_number}
                        maxLength={140}
                        required
                      />
                    </Field>
                    <Field label={t("recipientAddress")}>
                      <Input name="recipient_address" maxLength={70} required />
                    </Field>
                    {!selected.payout && (
                      <>
                        <Field label={t("beneficiaryName")}>
                          <Input
                            name="beneficiary_name"
                            defaultValue={selected.seller_name}
                            maxLength={70}
                            required
                          />
                        </Field>
                        <Field label={t("bankAccountNumber")}>
                          <Input name="bank_account" maxLength={34} required />
                        </Field>
                      </>
                    )}
                  </div>
                  <label className="flex gap-3 text-sm leading-6">
                    <input type="checkbox" required className="mt-1 shrink-0" />
                    {t("expenseEvidenceConfirmed")}
                  </label>
                  <Button disabled={busy || readonly}>
                    {t("generateAccountingPreview")}
                  </Button>
                </form>
              )}
              {draft && plan && (
                <div className="mt-6 space-y-4 rounded-2xl bg-muted p-5">
                  <h3 className="text-lg font-medium">
                    {t("reviewAccountingPreview")}
                  </h3>
                  <Entries lines={draft.lines} language={language} t={t} />
                  <p className="text-sm">{t("queueConfirmQuestion")}</p>
                  <Button
                    disabled={busy || readonly}
                    onClick={() =>
                      run(async () => {
                        await api(
                          `/accountant/requests/${selected.id}/queue`,
                          "POST",
                          plan,
                        );
                        reset();
                        changed();
                        setSuccess("addedToQueue");
                      })
                    }
                  >
                    {t("confirmAddQueue")}
                  </Button>
                </div>
              )}
              {["reject", "manual"].includes(mode) && (
                <form className="mt-6 grid gap-4" onSubmit={confirmAction}>
                  {mode === "reject" ? (
                    <Field label={t("rejectionReason")}>
                      <textarea
                        name="reason"
                        required
                        maxLength={5000}
                        className="min-h-28 rounded-xl border border-outline bg-background p-3"
                      />
                    </Field>
                  ) : (
                    <>
                      <p className="text-sm leading-6">
                        {t("manualLinksExplanation")}
                      </p>
                      <Field label={t("recognitionEntryNumber")}>
                        <Input name="recognition" required />
                      </Field>
                      <Field label={t("paymentEntryNumber")}>
                        <Input name="payment" required />
                      </Field>
                      <Field label={t("actualPaymentDate")}>
                        <Input
                          name="paid_on"
                          type="date"
                          defaultValue={today}
                          max={today}
                          required
                        />
                      </Field>
                      <Field label={t("accountingDate")}>
                        <Input
                          name="accounting_date"
                          type="date"
                          defaultValue={today}
                          max={today}
                          required
                        />
                      </Field>
                      <Field label={t("bankEvidenceFile")}>
                        <Input name="evidence_file" type="file" required />
                      </Field>
                      <Field label={t("bankEvidence")}>
                        <Input name="bank_reference" required maxLength={250} />
                      </Field>
                      <label className="flex gap-2">
                        <input type="checkbox" required />
                        {t("manualAlreadyDone")}
                      </label>
                    </>
                  )}
                  <Button disabled={busy || readonly}>{t("confirm")}</Button>
                </form>
              )}
            </Card>
          )}
          <RequestMessages
            request={selected}
            family="reimbursements"
            user={user}
            language={language}
            t={t}
            onStatus={(_, status) =>
              setSelected((value) => (value ? { ...value, status } : value))
            }
          />
        </div>
      )}
    </div>
  );
}
