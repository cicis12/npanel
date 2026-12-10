"use client";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type User } from "@/lib/api";
import { inboxChanged } from "@/lib/inbox";
import type {
  RequestReference,
  RequestStatus,
  RequestTimeline,
} from "@/lib/request-updates";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/icon";

export function RequestStatusBadge({
  status,
  t,
}: {
  status: RequestStatus;
  t: (key: string) => string;
}) {
  const color =
    status === "CLOSED" || status === "REJECTED"
      ? "bg-destructive/10 text-destructive"
      : status === "COMPLETED" ||
          status === "IN_PROGRESS" ||
          status === "READY_FOR_APPROVAL"
        ? "bg-accent-container text-accent-container-foreground"
        : "bg-nav-selected text-nav-selected-foreground";
  return (
    <span
      className={`inline-flex max-w-full items-center rounded-full px-3 py-1 text-xs font-medium ${color}`}
    >
      {t(`requestStatus_${status}`)}
    </span>
  );
}
export function RequestMessages({
  request,
  family,
  user,
  language,
  t,
  onStatus,
}: {
  request: RequestReference | null;
  family: "reimbursements" | "signature-requests";
  user: User;
  language: string;
  t: (key: string) => string;
  onStatus: (id: string, status: RequestStatus) => void;
}) {
  const [data, setData] = useState<RequestTimeline | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);
  const [writing, setWriting] = useState(false);
  const [reply, setReply] = useState("");
  const [choice, setChoice] = useState("");
  const [reason, setReason] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const change = useRef(onStatus);
  const pending = useRef(false);
  const nonce = useRef<{ intent: string; token: string } | null>(null);
  const acknowledged = useRef(new Set<string>());
  const id = request?.id;
  const base = `/${family}/${id}`;
  useEffect(() => {
    change.current = onStatus;
  }, [onStatus]);
  useEffect(() => {
    if (!id) return;
    let current = true,
      fetching = false;
    const load = async () => {
      if (fetching || pending.current) return;
      fetching = true;
      setLoading(true);
      try {
        const result = await api<RequestTimeline>(
          `${base}/messages?offset=${offset}`,
        );
        if (current && !pending.current) {
          setData(result);
          change.current(id, result.status);
        }
      } catch (err) {
        if (current)
          setError(err instanceof ApiError ? err.code : "network_error");
      } finally {
        fetching = false;
        if (current) setLoading(false);
      }
    };
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden) void load();
    }, 30_000);
    return () => {
      current = false;
      window.clearInterval(timer);
    };
  }, [id, base, offset, revision]);
  useEffect(() => {
    if (!data || !id || user.preview) return;
    let current = true,
      posting = false;
    const mark = async () => {
      const ids = data.events
        .map((event) => event.id)
        .filter((value) => !acknowledged.current.has(value));
      if (document.hidden || posting || !ids.length) return;
      posting = true;
      try {
        await api(`${base}/read`, "POST", { event_ids: ids });
        if (current) {
          ids.forEach((value) => acknowledged.current.add(value));
          inboxChanged();
        }
      } catch {
        /* Retry on next refresh. */
      } finally {
        posting = false;
      }
    };
    void mark();
    document.addEventListener("visibilitychange", mark);
    return () => {
      current = false;
      document.removeEventListener("visibilitychange", mark);
    };
  }, [data, id, base, user.preview]);
  const send = async (action: "approval" | "messages") => {
    if (pending.current || user.preview || !data) return;
    const values =
      action === "approval"
        ? { decision: choice, reason: choice === "REJECT" ? reason.trim() : "" }
        : { body: reply.trim() };
    const intent = JSON.stringify({ action, ...values });
    if (nonce.current?.intent !== intent)
      nonce.current = { intent, token: crypto.randomUUID() };
    pending.current = true;
    setWriting(true);
    setError("");
    setSuccess("");
    try {
      await api(`${base}/${action}`, "POST", {
        ...values,
        client_token: nonce.current.token,
      });
      nonce.current = null;
      setReply("");
      setChoice("");
      setReason("");
      setSuccess(
        action === "approval" ? "approvalDecisionSaved" : "requestReplySent",
      );
      setOffset(0);
      setRevision((value) => value + 1);
      inboxChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.code : "network_error");
      setRevision((value) => value + 1);
    } finally {
      pending.current = false;
      setWriting(false);
    }
  };
  const stamp = (value: string) =>
    new Intl.DateTimeFormat(language === "pl" ? "pl-PL" : "en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Europe/Warsaw",
    }).format(new Date(value));
  const disabled = writing || !!user.preview;
  return (
    <Card aria-label={t("requestMessages")}>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Icon name="description" />
          <h3 className="text-lg font-medium">{t("requestWorkflow")}</h3>
        </div>
        {request && (
          <Button
            variant="ghost"
            disabled={loading || writing}
            onClick={() => setRevision((value) => value + 1)}
          >
            {t("refreshMessages")}
          </Button>
        )}
      </div>
      {!request ? (
        <p className="text-sm text-muted-foreground">
          {t("selectRequestMessages")}
        </p>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 break-words font-medium">
              {t("requestConversationFor")}: {request.title}
            </p>
            <RequestStatusBadge status={data?.status || request.status} t={t} />
          </div>
          {error && (
            <p
              role="alert"
              className="mb-4 rounded-xl bg-destructive/10 p-3 text-sm text-destructive"
            >
              {t(error)}
            </p>
          )}
          {success && (
            <p
              role="status"
              className="mb-4 rounded-xl bg-accent-container p-3 text-sm text-accent-container-foreground"
            >
              {t(success)}
            </p>
          )}
          {!data && loading && <p role="status">{t("loading")}</p>}
          {data?.workflow && (
            <div className="mb-6 space-y-4">
              <p className="text-sm text-muted-foreground">
                {t("approvalPolicy")}:{" "}
                <strong>
                  {t(
                    data.workflow.policy === "ALL"
                      ? "approvalAll"
                      : "approvalAny",
                  )}
                </strong>
              </p>
              {!data.workflow.approvers.length && (
                <p role="alert" className="text-sm text-destructive">
                  {t("approval_configuration_unavailable")}
                </p>
              )}
              <ul className="space-y-2 rounded-2xl bg-muted p-4 text-sm">
                {data.workflow.approvers.map((approver) => (
                  <li
                    key={approver.id}
                    className="flex flex-wrap justify-between gap-2"
                  >
                    <span>
                      {approver.name}
                      {!approver.active && ` · ${t("inactive")}`}
                    </span>
                    <span>
                      {t(
                        approver.decision === "ACCEPT"
                          ? "approvalAccepted"
                          : approver.decision === "REJECT"
                            ? "approvalRejected"
                            : data.status === "IN_REVIEW"
                              ? "approvalPending"
                              : "approvalNotRequired",
                      )}
                      {approver.automatic && ` · ${t("approvalAutomatic")}`}
                    </span>
                  </li>
                ))}
              </ul>
              {data.workflow.can_decide && (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    void send("approval");
                  }}
                >
                  <fieldset
                    disabled={disabled}
                    className="space-y-4 rounded-2xl border border-outline p-5"
                  >
                    <legend className="px-2 font-medium">
                      {t("approvalDecision")}
                    </legend>
                    <label className="flex items-center gap-3 text-sm">
                      <input
                        type="radio"
                        name="approval"
                        value="ACCEPT"
                        checked={choice === "ACCEPT"}
                        required
                        onChange={() => setChoice("ACCEPT")}
                      />
                      {t("acceptRequest")}
                    </label>
                    <label className="flex items-center gap-3 text-sm">
                      <input
                        type="radio"
                        name="approval"
                        value="REJECT"
                        checked={choice === "REJECT"}
                        required
                        onChange={() => setChoice("REJECT")}
                      />
                      {t("rejectRequest")}
                    </label>
                    {choice === "REJECT" && (
                      <label className="grid gap-2 text-sm font-medium">
                        {t("rejectionReason")}
                        <textarea
                          value={reason}
                          onChange={(event) => setReason(event.target.value)}
                          required
                          maxLength={5000}
                          rows={4}
                          className="w-full min-w-0 rounded-xl border border-outline bg-background px-3 py-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        />
                      </label>
                    )}
                    <Button
                      type="submit"
                      disabled={
                        !choice || (choice === "REJECT" && !reason.trim())
                      }
                    >
                      {t(writing ? "busy" : "confirmApprovalDecision")}
                    </Button>
                  </fieldset>
                </form>
              )}
              {data.status === "IN_PROGRESS" && (
                <p className="rounded-2xl bg-accent-container p-4 text-sm text-accent-container-foreground">
                  {t(
                    data.workflow.destination === "ADMIN"
                      ? "routedToAdmins"
                      : "routedToAccountants",
                  )}
                </p>
              )}
              {data.status === "CLOSED" && (
                <p className="rounded-2xl bg-destructive/10 p-4 text-sm text-destructive">
                  {t("requestClosedRejected")}
                </p>
              )}
            </div>
          )}
          {data?.workflow?.can_reply && (
            <form
              className="mb-6"
              onSubmit={(event) => {
                event.preventDefault();
                void send("messages");
              }}
            >
              <fieldset disabled={disabled} className="space-y-3">
                <label className="grid gap-2 text-sm font-medium">
                  {t("replyToRequest")}
                  <textarea
                    required
                    maxLength={5000}
                    rows={4}
                    value={reply}
                    onChange={(event) => setReply(event.target.value)}
                    className="w-full min-w-0 rounded-xl border border-outline bg-background px-3 py-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  />
                </label>
                <Button type="submit" disabled={!reply.trim()}>
                  {t(writing ? "busy" : "sendRequestReply")}
                </Button>
              </fieldset>
            </form>
          )}
          <h3 className="mb-4 text-lg font-medium">
            {t("requestHistoryTitle")}
          </h3>
          <ol aria-label={t("requestHistory")} className="space-y-4">
            {data?.events.map((event) => (
              <li
                key={event.id}
                className={`rounded-2xl p-4 ${event.kind === "SUBMITTED" ? "bg-accent-container text-accent-container-foreground" : "bg-muted"}`}
              >
                <div className="mb-2 flex flex-wrap justify-between gap-2 text-xs">
                  <span className="font-medium">
                    {event.kind === "WORKFLOW"
                      ? t("requestSystem")
                      : event.author_name}
                  </span>
                  <time dateTime={event.created_at}>
                    {stamp(event.created_at)}
                  </time>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span>
                    {t(
                      event.kind === "SUBMITTED"
                        ? "requestSubmissionSuccess"
                        : event.kind === "WORKFLOW"
                          ? "approvalStarted"
                          : event.kind === "DECISION"
                            ? event.decision === "REJECT"
                              ? "approvalRejected"
                              : event.automatic
                                ? "approvalAutoAccepted"
                                : "approvalAccepted"
                            : event.kind === "ROUTED"
                              ? event.destination === "ADMIN"
                                ? "routedToAdmins"
                                : "routedToAccountants"
                              : event.kind === "STATUS"
                                ? "requestStatusChange"
                                : "requestAccountingReply",
                    )}
                  </span>
                  {event.status && event.kind !== "SUBMITTED" && (
                    <RequestStatusBadge status={event.status} t={t} />
                  )}
                </div>
                {event.body && (
                  <p className="mt-2 whitespace-pre-wrap break-words text-sm">
                    {event.body}
                  </p>
                )}
              </li>
            ))}
          </ol>
          {data && (offset > 0 || data.has_older) && (
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <Button
                variant="ghost"
                disabled={!data.has_older || loading || writing}
                onClick={() => setOffset((value) => value + 50)}
              >
                {t("olderMessages")}
              </Button>
              <Button
                variant="ghost"
                disabled={!offset || loading || writing}
                onClick={() => setOffset((value) => Math.max(0, value - 50))}
              >
                {t("newerMessages")}
              </Button>
            </div>
          )}
        </>
      )}
    </Card>
  );
}
