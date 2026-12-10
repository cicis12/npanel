"use client";
import { useEffect, useState } from "react";
import { api, ApiError, type Project, type User } from "@/lib/api";
import { type BudgetAccount, type BudgetReport, formatPln } from "@/lib/budget";
import { Icon, ProjectIcon } from "@/components/icon";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function BudgetWorkspace({
  user,
  scope,
  projects,
  language,
  t,
}: {
  user: User;
  scope: string;
  projects: Project[];
  language: string;
  t: (key: string) => string;
}) {
  const [report, setReport] = useState<BudgetReport | null>(null);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [unpaidOnly, setUnpaidOnly] = useState(false);
  const [asOf, setAsOf] = useState("");
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [accounts, setAccounts] = useState<BudgetAccount[] | null>(null);
  const [saving, setSaving] = useState(false);
  const financial = user.roles.some(
    (role) => role === "ADMIN" || role === "ACCOUNTANT",
  );
  const noProject = !financial && !projects.length;
  const reportScope = scope || "projects";
  const scopeName =
    scope === "general"
      ? t("generalBudget")
      : scope === "foundation"
        ? t("foundationBudget")
        : projects.find((project) => project.id === scope)?.name ||
          t("allProjects");
  useEffect(() => {
    if (noProject) {
      setLoading(false);
      return;
    }
    let current = true;
    setLoading(true);
    setError("");
    const timer = setTimeout(
      () => {
        const params = new URLSearchParams({
          scope: reportScope,
          q: query,
          offset: String(offset),
          unpaid_only: String(unpaidOnly),
        });
        if (asOf) params.set("as_of", asOf);
        api<BudgetReport>(`/budget?${params}`)
          .then((value) => {
            if (current) setReport(value);
          })
          .catch((err) => {
            if (current) {
              setReport(null);
              setError(err instanceof ApiError ? err.code : "network_error");
            }
          })
          .finally(() => {
            if (current) setLoading(false);
          });
      },
      query ? 200 : 0,
    );
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [reportScope, query, offset, asOf, revision, noProject, unpaidOnly]);
  const amount = (value: string | null) => formatPln(value, language);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          {projects.find((project) => project.id === scope) ? (
            <ProjectIcon
              project={projects.find((project) => project.id === scope)!}
            />
          ) : (
            <Icon name="account_balance" />
          )}
          <h2 className="text-xl font-medium">{scopeName}</h2>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-sm">
            {t("budgetAsOf")}
            <Input
              type="date"
              className="w-auto"
              value={asOf || report?.as_of || ""}
              onChange={(event) => {
                setAsOf(event.target.value);
                setOffset(0);
              }}
            />
          </label>
          <Button
            type="button"
            variant="ghost"
            onClick={() => setRevision((value) => value + 1)}
            disabled={loading}
          >
            <Icon name="refresh" />
            {t("reload")}
          </Button>
          {financial && !user.preview && (
            <Button
              type="button"
              variant="outline"
              disabled={saving}
              onClick={async () => {
                if (accounts) {
                  setAccounts(null);
                  return;
                }
                setSaving(true);
                setError("");
                try {
                  setAccounts(await api<BudgetAccount[]>("/budget/accounts"));
                } catch (err) {
                  setError(
                    err instanceof ApiError ? err.code : "network_error",
                  );
                } finally {
                  setSaving(false);
                }
              }}
            >
              <Icon name="settings" />
              {t("budgetAccountSettings")}
            </Button>
          )}
        </div>
      </div>
      {error && (
        <div
          role="alert"
          className="rounded-2xl bg-destructive/10 p-4 text-destructive"
        >
          {t(error)}
        </div>
      )}
      {noProject ? (
        <Card>{t("noProjects")}</Card>
      ) : (
        <>
          {accounts && (
            <Card>
              <h3 className="mb-2 text-lg font-medium">
                {t("budgetAccountSettings")}
              </h3>
              <p className="mb-5 text-sm text-muted-foreground">
                {t("budgetAccountsHint")}
              </p>
              {!accounts.length ? (
                <p>{t("budgetNoAccounts")}</p>
              ) : (
                <form
                  onSubmit={async (event) => {
                    event.preventDefault();
                    const values = new FormData(event.currentTarget);
                    setSaving(true);
                    setError("");
                    try {
                      await api("/budget/accounts", "PUT", {
                        cash_account_ids: values.getAll("cash"),
                        payable_account_ids: values.getAll("payable"),
                      });
                      setAccounts(null);
                      setRevision((value) => value + 1);
                    } catch (err) {
                      setError(
                        err instanceof ApiError ? err.code : "network_error",
                      );
                    } finally {
                      setSaving(false);
                    }
                  }}
                >
                  <fieldset disabled={saving} className="space-y-5">
                    {(["ASSET", "LIABILITY"] as const).map((type) => (
                      <fieldset key={type}>
                        <legend className="mb-3 text-sm font-medium">
                          {t(
                            type === "ASSET"
                              ? "budgetCashAccounts"
                              : "budgetPayableAccounts",
                          )}
                        </legend>
                        <div className="grid gap-2 sm:grid-cols-2">
                          {accounts
                            .filter((account) => account.type === type)
                            .map((account) => (
                              <label
                                key={account.id}
                                className="flex items-center gap-3 rounded-xl bg-muted p-3 text-sm"
                              >
                                <input
                                  type="checkbox"
                                  name={type === "ASSET" ? "cash" : "payable"}
                                  value={account.id}
                                  defaultChecked={!!account.kind}
                                />
                                <span>
                                  {account.code} · {account.name}
                                </span>
                              </label>
                            ))}
                        </div>
                      </fieldset>
                    ))}
                    <Button type="submit">{t(saving ? "busy" : "save")}</Button>
                  </fieldset>
                </form>
              )}
            </Card>
          )}
          {loading && !report && <p role="status">{t("loading")}</p>}
          {report && (
            <div aria-busy={loading} className="space-y-6">
              {(!report.cash_configured || !report.payables_configured) && (
                <Card>
                  <p className="text-sm">
                    {t(
                      financial
                        ? "budgetSetupRequired"
                        : "budgetSetupAskAccountant",
                    )}
                  </p>
                </Card>
              )}
              <Card className="flex min-h-64 w-full flex-col justify-center bg-nav-selected text-nav-selected-foreground sm:min-h-72 sm:p-10">
                <div className="flex items-center gap-3">
                  <Icon name="attach_money" className="size-6" />
                  <h3 className="text-base font-medium sm:text-lg">
                    {t("allocatedCash")}
                  </h3>
                </div>
                <p
                  data-testid="budget-allocatedCash"
                  className="my-5 break-words text-4xl font-semibold leading-tight tracking-tight tabular-nums sm:text-6xl xl:text-7xl"
                >
                  {amount(report.balance)}
                </p>
                <p
                  className="text-sm sm:text-base"
                  title={t("invoiceProjectionHint")}
                >
                  {t("includingUnpaidInvoices")}:{" "}
                  <span
                    data-testid="budget-afterInvoicePayments"
                    className="font-medium tabular-nums"
                  >
                    {amount(report.projected_balance)}
                  </span>
                </p>
              </Card>
              {!report.projection_complete &&
                report.cash_configured &&
                report.payables_configured && (
                  <p
                    role="status"
                    className="rounded-2xl bg-accent-container p-4 text-sm text-accent-container-foreground"
                  >
                    {t("budgetIncompleteInvoices")}
                  </p>
                )}
              <Card>
                <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <Icon name="history" />
                    <h3 className="text-lg font-medium">
                      {t("budgetActivity")}
                    </h3>
                  </div>
                  <div className="flex w-full flex-wrap items-center gap-4 lg:w-auto">
                    <label className="flex cursor-pointer items-center gap-2 whitespace-nowrap text-sm">
                      <input
                        type="checkbox"
                        checked={unpaidOnly}
                        onChange={(event) => {
                          setUnpaidOnly(event.target.checked);
                          setOffset(0);
                        }}
                      />
                      {t("onlyUnpaid")}
                    </label>
                    <label className="flex w-full items-center gap-2 rounded-xl border border-outline px-3 focus-within:ring-2 focus-within:ring-ring sm:w-80">
                      <Icon name="search" />
                      <Input
                        className="min-w-0 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0"
                        type="search"
                        aria-label={t("searchBudgetHistory")}
                        placeholder={t("searchBudgetHistory")}
                        maxLength={160}
                        value={query}
                        onChange={(event) => {
                          setQuery(event.target.value);
                          setOffset(0);
                        }}
                      />
                    </label>
                  </div>
                </div>
                {!report.activity.length ? (
                  <p className="py-6 text-sm text-muted-foreground">
                    {t(
                      query
                        ? "budgetNoMatches"
                        : unpaidOnly
                          ? !report.payables_configured
                            ? "budgetInvoicesUnknown"
                            : report.unmatched_payable_lines ||
                                report.invoice_reconciliation_issues
                              ? "noMatchedInvoices"
                              : "noUnpaidItems"
                          : "budgetNoChanges",
                    )}
                  </p>
                ) : (
                  <ol
                    className="divide-y divide-border"
                    aria-label={t("budgetActivity")}
                  >
                    {report.activity.map((item) => {
                      const change = BigInt(item.change.replace(".", ""));
                      return (
                        <li
                          key={item.id}
                          data-status={item.status}
                          data-posted-at={item.posted_at}
                          className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 py-5 md:grid-cols-[minmax(0,1fr)_7rem_minmax(11rem,auto)]"
                        >
                          <p className="min-w-0 break-words font-medium">
                            {item.name}
                          </p>
                          <span
                            className={`justify-self-end rounded-full px-3 py-1 text-xs font-medium md:justify-self-start ${item.status === "UNPAID" ? "bg-md-amber-100 text-on-primary" : "bg-accent-container text-accent-container-foreground"}`}
                          >
                            {t(item.status === "UNPAID" ? "unpaid" : "paid")}
                          </span>
                          <p
                            data-testid="budget-activity-change"
                            className={`col-start-2 row-start-2 justify-self-end text-right text-base font-semibold tabular-nums md:col-start-3 md:row-start-1 sm:text-lg ${change > 0n ? "text-positive" : change < 0n ? "text-destructive" : "text-muted-foreground"}`}
                          >
                            {change > 0n ? "+" : ""}
                            {amount(item.change)}
                          </p>
                          <p
                            className="col-start-1 row-start-2 min-w-0 break-words text-xs text-muted-foreground"
                            title={t("supportingDocument")}
                          >
                            {item.document_number}
                          </p>
                          <time
                            dateTime={item.posted_at}
                            title={t("budgetPostedAt")}
                            className="col-span-2 row-start-3 text-xs text-muted-foreground md:col-span-2 md:col-start-2 md:row-start-2 md:justify-self-end"
                          >
                            {new Intl.DateTimeFormat(
                              language === "pl" ? "pl-PL" : "en-GB",
                              {
                                dateStyle: "medium",
                                timeStyle: "short",
                                timeZone: "Europe/Warsaw",
                              },
                            ).format(new Date(item.posted_at))}
                          </time>
                          {item.needs_review && (
                            <p className="col-span-full text-xs text-destructive">
                              {t("invoiceNeedsReview")}
                            </p>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                )}
                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
                  <span className="text-xs text-muted-foreground">
                    {t("budgetResults")}: {report.activity_count}
                  </span>
                  <div className="flex gap-2">
                    <Button
                      variant="ghost"
                      disabled={!offset || loading}
                      onClick={() =>
                        setOffset((value) => Math.max(0, value - 50))
                      }
                    >
                      {t("previous")}
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={offset + 50 >= report.activity_count || loading}
                      onClick={() => setOffset((value) => value + 50)}
                    >
                      {t("next")}
                    </Button>
                  </div>
                </div>
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  );
}
