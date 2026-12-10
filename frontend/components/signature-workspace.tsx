"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, type Project, type User } from "@/lib/api";
import type {
  SignatureRequest,
  SignatureRequestDetails,
} from "@/lib/signatures";
import {
  RequestMessages,
  RequestStatusBadge,
} from "@/components/request-messages";
import type { RequestReference } from "@/lib/request-updates";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Icon, ProjectIcon } from "@/components/icon";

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
      {children}
    </Card>
  );
}

export function SignatureWorkspace({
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
  const [items, setItems] = useState<SignatureRequest[]>([]);
  const [details, setDetails] = useState<SignatureRequestDetails | null>(null);
  const [conversation, setConversation] = useState<RequestReference | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [allRequests, setAllRequests] = useState(false);
  const nonce = useRef<string | null>(null);
  const inFlight = useRef(false);
  const financial = user.roles.some(
    (role) => role === "ADMIN" || role === "ACCOUNTANT",
  );
  const project = projects.find((item) => item.id === scope);
  const readyScope = !!project || (scope === "general" && financial);
  useEffect(() => {
    let current = true;
    setLoading(true);
    setDetails(null);
    setError("");
    const query = new URLSearchParams({
      scope: allRequests && financial ? "all" : scope || "all",
      offset: String(offset),
    });
    api<SignatureRequest[]>(`/signature-requests?${query}`)
      .then((records) => {
        if (current) setItems(records);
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
  }, [scope, revision, offset, allRequests, financial]);
  const stamp = (value: string) =>
    new Intl.DateTimeFormat(language === "pl" ? "pl-PL" : "en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Europe/Warsaw",
    }).format(new Date(value));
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
            ? project?.name || t("generalBudget")
            : t("selectSignatureScope")}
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
          {t("signatureRequestSubmitted")}{" "}
          <span className="break-all font-mono text-xs">{saved}</span>
        </p>
      )}
      {!readyScope ? (
        <Card>{t("selectSignatureScope")}</Card>
      ) : (
        <form
          className="space-y-5"
          onChange={() => {
            if (!inFlight.current) nonce.current = null;
          }}
          onSubmit={async (event) => {
            event.preventDefault();
            if (inFlight.current || user.preview) return;
            const form = event.currentTarget;
            const fields = new FormData(form);
            const document = fields.get("document") as File | null;
            setError("");
            setSaved("");
            if (!document?.size) {
              setError("signature_file_required");
              return;
            }
            if (document.size > 20 * 1024 * 1024) {
              setError("document_too_large");
              return;
            }
            nonce.current ||= crypto.randomUUID();
            const data = new FormData();
            data.set(
              "data",
              JSON.stringify({
                client_token: nonce.current,
                project_id: scope === "general" ? null : scope,
                title: String(fields.get("title") || "").trim(),
                description: String(fields.get("description") || "").trim(),
              }),
            );
            data.set("document", document);
            inFlight.current = true;
            setBusy(true);
            try {
              const result = await api<SignatureRequest>(
                "/signature-requests",
                "POST",
                data,
              );
              form.reset();
              nonce.current = null;
              setSaved(result.id);
              setConversation(result);
              setOffset(0);
              setRevision((value) => value + 1);
            } catch (err) {
              setError(err instanceof ApiError ? err.code : "network_error");
            } finally {
              inFlight.current = false;
              setBusy(false);
            }
          }}
        >
          <fieldset disabled={busy || !!user.preview} className="space-y-5">
            <Section number={1} title={t("signatureTitle")} icon="description">
              <label className="grid gap-2 text-sm font-medium">
                {t("signatureTitle")}
                <Input name="title" required maxLength={250} />
              </label>
            </Section>
            <Section
              number={2}
              title={t("signatureDescription")}
              icon="description"
            >
              <label className="grid gap-2 text-sm font-medium">
                {t("signatureDescription")}
                <textarea
                  name="description"
                  required
                  maxLength={5000}
                  rows={4}
                  className="min-w-0 w-full rounded-xl border border-outline bg-background px-3 py-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
              </label>
            </Section>
            <Section number={3} title={t("signatureDocument")} icon="upload">
              <label className="grid min-w-0 gap-2 text-sm font-medium">
                {t("signatureUpload")}
                <Input
                  type="file"
                  name="document"
                  required
                  className="h-auto py-3"
                />
              </label>
              <p className="mt-3 text-xs leading-5 text-muted-foreground">
                {t("signatureUploadHint")}
              </p>
            </Section>
            <div className="flex flex-wrap items-center gap-4">
              <Button type="submit">
                <Icon name="check" />
                {t(busy ? "busy" : "submitSignatureRequest")}
              </Button>
              <p className="text-xs text-muted-foreground">
                {t("signatureRequestDestination")}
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
              {t("submittedSignatureRequests")}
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
        {loading ? (
          <p role="status" className="text-sm text-muted-foreground">
            {t("loading")}
          </p>
        ) : !items.length ? (
          <p className="text-sm text-muted-foreground">
            {t("noSignatureRequests")}
          </p>
        ) : (
          <div className="divide-y divide-border">
            {items.map((item) => (
              <div
                key={item.id}
                data-request-id={item.id}
                className="flex flex-wrap items-center justify-between gap-4 py-4"
              >
                <div className="min-w-0 flex-1 basis-52">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="break-words font-medium">{item.title}</p>
                    <RequestStatusBadge status={item.status} t={t} />
                  </div>
                  <p className="mt-1 break-words text-xs text-muted-foreground">
                    {item.project_name || t("generalBudget")} ·{" "}
                    {item.requester_name} · {stamp(item.created_at)}
                  </p>
                  <p className="mt-1 break-all text-xs text-muted-foreground">
                    {item.file_name}
                  </p>
                </div>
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
                        await api<SignatureRequestDetails>(
                          `/signature-requests/${item.id}`,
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
          <p className="whitespace-pre-wrap break-words text-sm">
            {details.description}
          </p>
          <p className="my-5 break-all text-sm text-muted-foreground">
            {details.file_name}
          </p>
          <Button asChild variant="outline">
            <a href={details.attachment_url} download>
              {t("downloadSignatureOriginal")}
            </a>
          </Button>
        </Card>
      )}
      <RequestMessages
        key={conversation?.id || "none"}
        request={conversation}
        family="signature-requests"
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
