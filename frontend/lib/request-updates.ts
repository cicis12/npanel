export type RequestStatus =
  | "SUBMITTED"
  | "IN_REVIEW"
  | "NEEDS_INFORMATION"
  | "READY_FOR_APPROVAL"
  | "REJECTED"
  | "IN_PROGRESS"
  | "CLOSED"
  | "COMPLETED";
export type RequestReference = {
  id: string;
  title: string;
  status: RequestStatus;
};
export type RequestEvent = {
  id: string;
  kind: "SUBMITTED" | "MESSAGE" | "STATUS" | "WORKFLOW" | "DECISION" | "ROUTED";
  status: RequestStatus | null;
  decision: "ACCEPT" | "REJECT" | null;
  automatic: boolean;
  destination: "ADMIN" | "ACCOUNTANT" | null;
  body: string | null;
  author_id: string;
  author_name: string;
  created_at: string;
};
export type RequestTimeline = {
  status: RequestStatus;
  status_version: string;
  allowed_statuses: Exclude<RequestStatus, "SUBMITTED">[];
  workflow: {
    status: RequestStatus;
    policy: "ALL" | "ANY";
    can_decide: boolean;
    can_reply: boolean;
    destination: "ADMIN" | "ACCOUNTANT";
    approvers: {
      id: string;
      name: string;
      active: boolean;
      decision: "ACCEPT" | "REJECT" | null;
      automatic: boolean;
    }[];
  } | null;
  events: RequestEvent[];
  has_older: boolean;
  offset: number;
};
