"use client";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type User } from "@/lib/api";
import { reimbursementAmount } from "@/lib/reimbursements";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/icon";

type Account = {
  id: string;
  code: string;
  name: string;
  type: string;
  description: string;
  classification: string | null;
  is_configured: boolean;
  used: boolean;
};
type Pair = { debit: string; credit: string };
type BalanceRow = {
  id: string;
  code: string;
  name: string;
  opening: Pair;
  period_opening: Pair;
  period: Pair;
  ytd: Pair;
  closing: Pair;
};
type Trial = {
  rows: BalanceRow[];
  totals: Omit<BalanceRow, "id" | "code" | "name">;
  balanced: boolean;
  generated_at: string;
};
type LedgerRow = {
  id: string;
  entry_num: string;
  journal_position: number;
  accounting_date: string;
  document_date: string;
  operation_date: string;
  description: string;
  document_reference: string;
  side: string;
  amount: string;
  amount_currency: string;
  currency: string;
  exchange_rate: string;
  rate_reference: string;
  balance: Pair;
  lines: { code: string; side: string; amount: string }[];
};
type Ledger = {
  account: Account;
  rows: LedgerRow[];
  opening: Pair;
  has_more: boolean;
};
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid min-w-0 gap-2 text-sm">
      <span>{label}</span>
      {children}
    </label>
  );
}
const selectClass =
  "h-12 w-full rounded-xl border border-outline bg-background px-3 disabled:opacity-70";
export function ManageAccounts({
  user,
  language,
  t,
}: {
  user: User;
  language: string;
  t: (key: string) => string;
}) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [screen, setScreen] = useState<"accounts" | "ledger" | "trial">(
    "accounts",
  );
  const [selected, setSelected] = useState<Account | null>(null);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Warsaw",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const [yearStart, setYearStart] = useState(today.slice(0, 4) + "-01-01");
  const [start, setStart] = useState(today.slice(0, 4) + "-01-01");
  const [end, setEnd] = useState(today);
  const readonly = !!user.preview;
  const money = (value: string) => reimbursementAmount(value, "PLN", language);
  const params = `start=${start}&end=${end}&year_start=${yearStart}`;
  useEffect(() => {
    let current = true;
    api<Account[]>("/accountant/accounts")
      .then((data) => {
        if (current) setAccounts(data);
      })
      .catch((e) => {
        if (current) setError(e instanceof ApiError ? e.code : "server_error");
      });
    return () => {
      current = false;
    };
  }, [revision]);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.code : "server_error");
    } finally {
      setBusy(false);
    }
  }
  function typeSelect(value?: string, locked = false) {
    return (
      <select
        name="type"
        defaultValue={value || "ASSET"}
        disabled={locked}
        className={selectClass}
      >
        {["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"].map((type) => (
          <option key={type} value={type}>
            {t(`accountType_${type}`)}
          </option>
        ))}
      </select>
    );
  }
  async function save(event: FormEvent<HTMLFormElement>, account: Account) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async () => {
      await api(`/accountant/accounts/${account.id}`, "PUT", {
        code: account.used ? account.code : data.get("code"),
        name: account.used ? account.name : data.get("name"),
        type: account.used ? account.type : data.get("type"),
        description: data.get("description"),
        classification: account.used
          ? account.classification
          : data.get("classification") || null,
        is_configured: account.used || data.get("is_configured") === "on",
      });
      setRevision((v) => v + 1);
      setNotice("accountDetailsSaved");
    });
  }
  async function loadLedger(account: Account, page = 0) {
    await run(async () => {
      const result = await api<Ledger>(
        `/accountant/accounts/${account.id}/ledger?${params}&offset=${page}`,
      );
      setLedger(result);
      setSelected(account);
      setOffset(page);
      setScreen("ledger");
    });
  }
  async function loadTrial() {
    await run(async () => {
      setTrial(await api<Trial>(`/accountant/trial-balance?${params}`));
      setScreen("trial");
    });
  }
  const columns = [
    "opening",
    "period_opening",
    "period",
    "ytd",
    "closing",
  ] as const;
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
      {notice && (
        <p role="status" className="rounded-2xl bg-accent-container p-4">
          {t(notice)}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        {screen !== "accounts" && (
          <Button
            variant="ghost"
            onClick={() => {
              setScreen("accounts");
              setError("");
            }}
          >
            <Icon name="arrow_back" />
            {t("manageAccounts")}
          </Button>
        )}
        <Button disabled={busy} onClick={loadTrial}>
          {t("showAccountSummary")}
        </Button>
        {screen === "accounts" && (
          <Button
            variant="outline"
            disabled={readonly}
            onClick={() => setCreating(!creating)}
          >
            {t("createFiscalAccount")}
          </Button>
        )}
      </div>
      <Card>
        <form
          className="flex flex-wrap items-end gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (screen === "ledger" && selected) void loadLedger(selected);
            else void loadTrial();
          }}
        >
          <Field label={t("fiscalYearStart")}>
            <Input
              type="date"
              value={yearStart}
              onChange={(e) => {
                setYearStart(e.target.value);
                setTrial(null);
                setLedger(null);
              }}
              required
            />
          </Field>
          <Field label={t("reportStart")}>
            <Input
              type="date"
              value={start}
              onChange={(e) => {
                setStart(e.target.value);
                setTrial(null);
                setLedger(null);
              }}
              required
            />
          </Field>
          <Field label={t("reportEnd")}>
            <Input
              type="date"
              value={end}
              onChange={(e) => {
                setEnd(e.target.value);
                setTrial(null);
                setLedger(null);
              }}
              required
            />
          </Field>
          <Button variant="outline" disabled={busy}>
            {t("showReport")}
          </Button>
          <p className="w-full text-xs leading-5 text-muted-foreground">
            {t("postedReportsOnly")}
          </p>
        </form>
      </Card>
      {screen === "accounts" && (
        <>
          {creating && (
            <Card>
              <form
                className="grid gap-4 sm:grid-cols-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  void run(async () => {
                    await api("/accountant/accounts", "POST", {
                      code: data.get("code"),
                      name: data.get("name"),
                      type: data.get("type"),
                    });
                    setRevision((v) => v + 1);
                    setCreating(false);
                    setNotice("accountCreatedIncomplete");
                  });
                }}
              >
                <Field label={t("accountCode")}>
                  <Input
                    name="code"
                    required
                    pattern="[0-9]{3}(-[0-9]+)*"
                    maxLength={50}
                  />
                </Field>
                <Field label={t("accountName")}>
                  <Input name="name" required maxLength={250} />
                </Field>
                <Field label={t("accountType")}>{typeSelect()}</Field>
                <p className="text-sm text-muted-foreground">
                  {t("newAccountIncompleteHint")}
                </p>
                <Button disabled={busy || readonly}>
                  {t("createFiscalAccount")}
                </Button>
              </form>
            </Card>
          )}
          <div className="space-y-3">
            {accounts.map((account) => (
              <details
                key={account.id}
                name="fiscal-accounts"
                className="group rounded-3xl bg-card"
                data-account-code={account.code}
              >
                <summary className="flex cursor-pointer list-none flex-wrap items-center gap-3 rounded-3xl p-5 outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <Icon
                    name="chevron_right"
                    className="size-5 transition-transform group-open:rotate-90"
                  />
                  <strong className="font-semibold">{account.code}</strong>
                  <span className="min-w-0 flex-1 text-sm">{account.name}</span>
                  <span
                    className={`rounded-full px-3 py-1 text-xs ${account.is_configured ? "bg-accent-container text-accent-container-foreground" : "bg-nav-selected text-nav-selected-foreground"}`}
                  >
                    {t(
                      account.is_configured
                        ? "accountConfigured"
                        : "accountIncomplete",
                    )}
                  </span>
                </summary>
                <form
                  className="grid gap-5 border-t border-border p-5 sm:grid-cols-2"
                  onSubmit={(e) => save(e, account)}
                >
                  <Field label={t("accountCode")}>
                    <Input
                      name="code"
                      defaultValue={account.code}
                      readOnly={account.used}
                      maxLength={50}
                      pattern="[0-9]{3}(-[0-9]+)*"
                      required
                    />
                  </Field>
                  <Field label={t("accountName")}>
                    <Input
                      name="name"
                      defaultValue={account.name}
                      readOnly={account.used}
                      maxLength={250}
                      required
                    />
                  </Field>
                  <Field label={t("accountType")}>
                    {typeSelect(account.type, account.used)}
                  </Field>
                  <div className="relative grid min-w-0 gap-2 text-sm">
                    <div className="flex items-center gap-1">
                      <label htmlFor={`classification-${account.id}`}>
                        {t("budgetClassification")}
                      </label>
                      <details>
                        <summary
                          aria-label={t("budgetClassificationHelp")}
                          className="grid size-8 cursor-pointer list-none place-items-center rounded-full text-muted-foreground outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden"
                        >
                          <span
                            aria-hidden="true"
                            className="grid size-5 place-items-center rounded-full border border-current text-xs font-semibold"
                          >
                            ?
                          </span>
                        </summary>
                        <div
                          role="note"
                          className="absolute inset-x-0 top-full z-20 mt-2 space-y-3 rounded-2xl border border-border bg-card p-4 text-sm leading-5 text-foreground shadow-lg"
                        >
                          <p className="font-medium">
                            {t("budgetClassificationHelpIntro")}
                          </p>
                          <p>{t("budgetClassificationHelpCash")}</p>
                          <p>{t("budgetClassificationHelpPayable")}</p>
                          <p>{t("budgetClassificationHelpNone")}</p>
                        </div>
                      </details>
                    </div>
                    <select
                      id={`classification-${account.id}`}
                      name="classification"
                      defaultValue={account.classification || ""}
                      disabled={account.used}
                      className={selectClass}
                    >
                      <option value="">{t("noClassification")}</option>
                      <option value="CASH">{t("cashClassification")}</option>
                      <option value="PAYABLE">
                        {t("payableClassification")}
                      </option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <Field label={t("accountPurpose")}>
                      <textarea
                        name="description"
                        aria-label={t("accountPurpose")}
                        aria-describedby={`account-purpose-hint-${account.id}`}
                        defaultValue={account.description}
                        maxLength={5000}
                        className="min-h-28 rounded-xl border border-outline bg-background p-3"
                      />
                      <span
                        id={`account-purpose-hint-${account.id}`}
                        className="text-xs leading-5 text-muted-foreground"
                      >
                        {t("accountPurposeHint")}
                      </span>
                    </Field>
                  </div>
                  {account.used && (
                    <p className="text-sm text-muted-foreground sm:col-span-2">
                      {t("usedAccountLocked")}
                    </p>
                  )}
                  <label className="flex items-start gap-3 text-sm sm:col-span-2">
                    <input
                      name="is_configured"
                      type="checkbox"
                      defaultChecked={account.is_configured}
                      disabled={account.used || readonly}
                      className="mt-1"
                    />
                    {t("accountConfigurationConfirmed")}
                  </label>
                  <div className="flex flex-wrap gap-3 sm:col-span-2">
                    <Button disabled={busy || readonly}>{t("save")}</Button>
                    <Button
                      type="button"
                      variant="outline"
                      disabled={busy}
                      onClick={() => loadLedger(account)}
                    >
                      {t("viewAccountLedger")}
                    </Button>
                  </div>
                </form>
              </details>
            ))}
          </div>
        </>
      )}
      {screen === "trial" && trial && (
        <Card>
          <h2 className="text-xl font-medium">{t("trialBalanceTitle")}</h2>
          <p className="my-3 text-sm text-muted-foreground">
            {start} — {end} · PLN · {t("generatedAt")}{" "}
            {new Date(trial.generated_at).toLocaleString(
              language === "pl" ? "pl-PL" : "en-GB",
            )}
          </p>
          {!trial.balanced && (
            <p role="alert" className="my-4 text-destructive">
              {t("trialNotBalanced")}
            </p>
          )}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-left text-sm">
              <thead>
                <tr>
                  <th rowSpan={2} className="p-3">
                    {t("fiscalAccount")}
                  </th>
                  {columns.map((key) => (
                    <th
                      key={key}
                      colSpan={2}
                      className="border-l border-border p-3"
                    >
                      {t(`trial_${key}`)}
                    </th>
                  ))}
                </tr>
                <tr>
                  {columns.map((key) => (
                    <FragmentPair key={key} t={t} />
                  ))}
                </tr>
              </thead>
              <tbody>
                {trial.rows.map((row) => (
                  <tr key={row.id} className="border-t border-border">
                    <td className="p-3">
                      <button
                        className="text-left hover:underline"
                        onClick={() => {
                          const account = accounts.find((a) => a.id === row.id);
                          if (account) void loadLedger(account);
                        }}
                      >
                        {row.code} · {row.name}
                      </button>
                    </td>
                    {columns.flatMap((key) => [
                      <td
                        key={key + "d"}
                        className="whitespace-nowrap p-3 tabular-nums"
                      >
                        {money(row[key].debit)}
                      </td>,
                      <td
                        key={key + "c"}
                        className="whitespace-nowrap p-3 tabular-nums"
                      >
                        {money(row[key].credit)}
                      </td>,
                    ])}
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t-2 border-border font-semibold">
                  <td className="p-3">{t("total")}</td>
                  {columns.flatMap((key) => [
                    <td key={key + "d"} className="whitespace-nowrap p-3">
                      {money(trial.totals[key].debit)}
                    </td>,
                    <td key={key + "c"} className="whitespace-nowrap p-3">
                      {money(trial.totals[key].credit)}
                    </td>,
                  ])}
                </tr>
              </tfoot>
            </table>
          </div>
        </Card>
      )}
      {screen === "ledger" && ledger && (
        <div className="space-y-4">
          <Card>
            <h2 className="text-xl font-medium">
              {t("accountLedgerTitle")}: {ledger.account.code} ·{" "}
              {ledger.account.name}
            </h2>
            <p className="mt-3 text-sm">
              {t("periodOpening")}: {t("debit")} {money(ledger.opening.debit)} ·{" "}
              {t("credit")} {money(ledger.opening.credit)}
            </p>
          </Card>
          {!ledger.rows.length && <Card>{t("noAccountEntries")}</Card>}
          {ledger.rows.map((row) => (
            <Card key={row.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="font-medium">
                    {row.entry_num} · {row.document_reference}
                  </h3>
                  <p className="mt-2 text-sm">{row.description}</p>
                  <p className="mt-2 text-xs text-muted-foreground">
                    {t("accountingDate")}: {row.accounting_date} ·{" "}
                    {t("operationDate")}: {row.operation_date} ·{" "}
                    {t("documentDate")}: {row.document_date}
                  </p>
                </div>
                <strong>
                  {t(row.side === "DEBIT" ? "debit" : "credit")}{" "}
                  {money(row.amount)}
                </strong>
              </div>
              <p className="mt-3 text-sm">
                {t("runningBalance")}: {t("debit")} {money(row.balance.debit)} ·{" "}
                {t("credit")} {money(row.balance.credit)}
              </p>
              {row.currency !== "PLN" && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {reimbursementAmount(
                    row.amount_currency,
                    row.currency,
                    language,
                  )}{" "}
                  · {row.exchange_rate} · {row.rate_reference}
                </p>
              )}
              <details className="mt-4">
                <summary className="cursor-pointer text-sm font-medium">
                  {t("showFullJournal")}
                </summary>
                <div className="mt-3 divide-y divide-border">
                  {row.lines.map((line, i) => (
                    <div
                      key={i}
                      className="flex justify-between gap-4 py-2 text-sm"
                    >
                      <span>{line.code}</span>
                      <span>
                        {t(line.side === "DEBIT" ? "debit" : "credit")}{" "}
                        {money(line.amount)}
                      </span>
                    </div>
                  ))}
                </div>
              </details>
            </Card>
          ))}
          <div className="flex justify-end gap-3">
            <Button
              variant="ghost"
              disabled={!offset || busy}
              onClick={() =>
                selected && loadLedger(selected, Math.max(0, offset - 50))
              }
            >
              {t("previous")}
            </Button>
            <Button
              variant="ghost"
              disabled={!ledger.has_more || busy}
              onClick={() => selected && loadLedger(selected, offset + 50)}
            >
              {t("next")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
function FragmentPair({ t }: { t: (key: string) => string }) {
  return (
    <>
      <th className="p-3">{t("debit")}</th>
      <th className="p-3">{t("credit")}</th>
    </>
  );
}
