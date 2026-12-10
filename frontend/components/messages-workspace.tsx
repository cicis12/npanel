"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError, type User } from "@/lib/api";
import { INBOX_CHANGED, type InboxThread } from "@/lib/inbox";
import {
  RequestMessages,
  RequestStatusBadge,
} from "@/components/request-messages";
import { RequestSummary, type FullRequest } from "@/components/request-summary";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/icon";

export function MessagesWorkspace({
  user,
  language,
  t,
}: {
  user: User;
  language: string;
  t: (key: string) => string;
}) {
  const [items, setItems] = useState<InboxThread[]>([]);
  const [selected, setSelected] = useState<InboxThread | null>(null);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const conversation = useRef<HTMLDivElement>(null);
  const [detail, setDetail] = useState<
    (FullRequest & { family: string }) | null
  >(null);
  const [detailError, setDetailError] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);
  const selectedId = selected?.id;
  const selectedFamily = selected?.family;
  useEffect(() => {
    if (!selectedId || !selectedFamily) return;
    let current = true;
    setDetailLoading(true);
    setDetailError("");
    api<FullRequest>(`/${selectedFamily}/${selectedId}`)
      .then((data) => {
        if (current)
          setDetail({ ...data, id: selectedId, family: selectedFamily });
      })
      .catch((err) => {
        if (current)
          setDetailError(err instanceof ApiError ? err.code : "network_error");
      })
      .finally(() => {
        if (current) setDetailLoading(false);
      });
    return () => {
      current = false;
    };
  }, [selectedId, selectedFamily]);
  useEffect(() => {
    let current = true;
    let pending = false;
    let queued = false;
    const refresh = async () => {
      if (document.hidden) return;
      if (pending) {
        queued = true;
        return;
      }
      pending = true;
      setLoading(true);
      try {
        const query = new URLSearchParams({
          unread_only: String(unreadOnly),
          offset: String(offset),
        });
        const data = await api<{ items: InboxThread[]; has_more: boolean }>(
          `/messages?${query}`,
        );
        if (current) {
          setItems(data.items);
          setMore(data.has_more);
          setError("");
        }
      } catch (err) {
        if (current)
          setError(err instanceof ApiError ? err.code : "network_error");
      } finally {
        pending = false;
        if (current && queued) {
          queued = false;
          void refresh();
        }
        if (current) setLoading(false);
      }
    };
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, 30_000);
    window.addEventListener(INBOX_CHANGED, refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      current = false;
      window.clearInterval(timer);
      window.removeEventListener(INBOX_CHANGED, refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [offset, unreadOnly, revision]);
  const kindLabel = (item: InboxThread) =>
    t(
      item.request_kind === "SIGNATURE"
        ? "signatures"
        : item.request_kind === "TRANSFER"
          ? "transfers"
          : "reimbursements",
    );
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <Card
        aria-label={t("messageInbox")}
        className={selected ? "hidden" : "flex min-w-0 flex-1 flex-col"}
      >
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={unreadOnly}
              onChange={(event) => {
                setUnreadOnly(event.target.checked);
                setOffset(0);
              }}
            />
            {t("onlyUnreadMessages")}
          </label>
          <Button
            variant="ghost"
            disabled={loading}
            onClick={() => setRevision((value) => value + 1)}
          >
            {t("refreshMessages")}
          </Button>
        </div>
        {error && (
          <p role="alert" className="mb-4 text-sm text-destructive">
            {t(error)}
          </p>
        )}
        {loading && !items.length ? (
          <p role="status">{t("loading")}</p>
        ) : !items.length ? (
          <p className="text-sm text-muted-foreground">
            {t(unreadOnly ? "noUnreadMessages" : "noInboxMessages")}
          </p>
        ) : (
          <div className="divide-y divide-border">
            {items.map((item) => {
              const expanded =
                selected?.id === item.id && selected.family === item.family;
              return (
                <div key={`${item.family}:${item.id}`} className="py-2">
                  <button
                    type="button"
                    data-inbox-request={item.id}
                    aria-expanded={expanded}
                    aria-controls="inbox-open-message"
                    className={`flex w-full items-start gap-3 rounded-2xl p-4 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring ${item.unread_count > 0 ? "font-semibold" : "font-normal"} ${expanded ? "bg-nav-selected text-nav-selected-foreground" : "hover:bg-muted"}`}
                    onClick={() => {
                      setSelected(expanded ? null : item);
                      if (!expanded)
                        window.requestAnimationFrame(() => {
                          conversation.current?.focus({ preventScroll: true });
                          conversation.current?.scrollIntoView({
                            behavior: "smooth",
                            block: "start",
                          });
                        });
                    }}
                  >
                    {item.unread_count > 0 ? (
                      <span
                        role="img"
                        aria-label={t("unreadMessages")}
                        className="mt-1.5 size-2.5 shrink-0 rounded-full bg-blue-600"
                      />
                    ) : (
                      <span aria-hidden="true" className="size-2.5 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-start justify-between gap-4">
                        <p className="min-w-0 break-words text-base">
                          {item.title}
                        </p>
                        <div className="max-w-[55%] shrink-0">
                          <RequestStatusBadge status={item.status} t={t} />
                        </div>
                      </div>
                      <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm opacity-75">
                        <div className="flex min-w-0 gap-1">
                          <dt className="font-medium">{t("messageFrom")}:</dt>
                          <dd className="min-w-0 break-words">
                            {item.author_name}
                          </dd>
                        </div>
                        <div className="flex min-w-0 gap-1">
                          <dt className="font-medium">{t("messageType")}:</dt>
                          <dd className="min-w-0 break-words">
                            {kindLabel(item)}
                          </dd>
                        </div>
                        <div className="flex min-w-0 gap-1">
                          <dt className="font-medium">
                            {t("messageProject")}:
                          </dt>
                          <dd className="min-w-0 break-words">
                            {item.project_name || t("generalBudget")}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  </button>
                </div>
              );
            })}
          </div>
        )}
        <div className="mt-auto flex justify-end gap-2 pt-5">
          <Button
            variant="ghost"
            disabled={!offset || loading}
            onClick={() => setOffset((value) => Math.max(0, value - 50))}
          >
            {t("previous")}
          </Button>
          <Button
            variant="ghost"
            disabled={!more || loading}
            onClick={() => setOffset((value) => value + 50)}
          >
            {t("next")}
          </Button>
        </div>
      </Card>
      {selected && (
        <div
          id="inbox-open-message"
          ref={conversation}
          tabIndex={-1}
          className="min-w-0 flex-1 scroll-mt-24 space-y-4 outline-none"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-medium">{selected.title}</h2>
            <Button
              variant="ghost"
              className="h-11 w-11 shrink-0 p-0"
              aria-label={t("closeMessage")}
              title={t("closeMessage")}
              onClick={() => setSelected(null)}
            >
              <Icon name="close" />
            </Button>
          </div>
          {detailError && (
            <p role="alert" className="text-sm text-destructive">
              {t(detailError)}
            </p>
          )}
          {detailLoading && <p role="status">{t("loading")}</p>}
          {detail?.id === selected.id && detail.family === selected.family && (
            <RequestSummary request={detail} language={language} t={t} />
          )}
          <RequestMessages
            key={`${selected.family}:${selected.id}`}
            request={selected}
            family={selected.family}
            user={user}
            language={language}
            t={t}
            onStatus={(id, status) => {
              setSelected((current) =>
                current?.id === id && current.status !== status
                  ? { ...current, status }
                  : current,
              );
              setItems((rows) =>
                rows.map((row) =>
                  row.id === id &&
                  row.family === selected.family &&
                  row.status !== status
                    ? { ...row, status }
                    : row,
                ),
              );
            }}
          />
        </div>
      )}
    </div>
  );
}
