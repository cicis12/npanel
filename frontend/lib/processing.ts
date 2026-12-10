import { useEffect, useState } from "react";
import { api, type User } from "@/lib/api";
import type { Reimbursement } from "@/lib/reimbursements";
import { inboxChanged } from "@/lib/inbox";
export const QUEUE_CHANGED = "npanel:queue-changed";
export function processingChanged() {
  window.dispatchEvent(new Event(QUEUE_CHANGED));
  inboxChanged();
}
export type QueueItem = {
  id: string;
  request: Reimbursement;
  entry_id: string;
  entry_num: string | null;
  posted: boolean;
  accounting_date: string;
  export_id: string | null;
  payment: {
    method: string;
    beneficiary_name: string;
    bank_account: string | null;
    phone: string | null;
    source_account: string;
    recipient_address: string;
    title: string;
  };
  lines: { code: string; side: string; amount: string }[];
};
export function useQueueCount(user: User | null) {
  const key = user ? `${user.id}:${user.preview?.user_id || ""}` : "";
  const allowed = !!user?.roles.some((r) =>
    ["ADMIN", "ACCOUNTANT"].includes(r),
  );
  const [state, setState] = useState({ key: "", count: 0 });
  useEffect(() => {
    if (!allowed) return;
    let current = true;
    async function refresh() {
      try {
        const result = await api<{ count: number }>("/accountant/queue/count");
        if (current) setState({ key, count: result.count });
      } catch {
        /* Keep the last known count while offline. */
      }
    }
    void refresh();
    const timer = setInterval(refresh, 30000);
    window.addEventListener(QUEUE_CHANGED, refresh);
    window.addEventListener("focus", refresh);
    return () => {
      current = false;
      clearInterval(timer);
      window.removeEventListener(QUEUE_CHANGED, refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [key, allowed]);
  return allowed && state.key === key ? state.count : 0;
}
