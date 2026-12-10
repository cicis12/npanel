import { useEffect, useState } from "react";
import { api, type User } from "@/lib/api";
import type { RequestStatus } from "@/lib/request-updates";

export type InboxThread = {
  id: string;
  family: "reimbursements" | "signature-requests";
  request_kind: "REIMBURSEMENT" | "TRANSFER" | "SIGNATURE";
  title: string;
  status: RequestStatus;
  project_name: string | null;
  requester_name: string;
  author_name: string;
  updated_at: string;
  kind: "SUBMITTED" | "MESSAGE" | "STATUS" | "WORKFLOW" | "DECISION" | "ROUTED";
  preview: string | null;
  unread_count: number;
};
export const INBOX_CHANGED = "npanel:inbox-changed";
export function inboxChanged() {
  window.dispatchEvent(new Event(INBOX_CHANGED));
}

export function useUnreadMessages(user: User | null) {
  const key = user ? `${user.id}:${user.preview?.user_id || ""}` : "";
  const [state, setState] = useState({ key: "", count: 0 });
  useEffect(() => {
    if (!key) return;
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
      try {
        const result = await api<{ unread_count: number }>("/messages/unread");
        if (current) setState({ key, count: result.unread_count });
      } catch {
        /* Retain the last known dot while offline. */
      } finally {
        pending = false;
        if (current && queued) {
          queued = false;
          void refresh();
        }
      }
    };
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, 30_000);
    window.addEventListener(INBOX_CHANGED, refresh);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      current = false;
      window.clearInterval(timer);
      window.removeEventListener(INBOX_CHANGED, refresh);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [key]);
  return state.key === key ? state.count : 0;
}
