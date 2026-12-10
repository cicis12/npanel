import type { RequestStatus } from "@/lib/request-updates";

export type SignatureRequest = {
  id: string;
  project_id: string | null;
  project_name: string | null;
  requester_id: string;
  requester_name: string;
  title: string;
  status: RequestStatus;
  file_name: string;
  file_size: number;
  created_at: string;
};

export type SignatureRequestDetails = SignatureRequest & {
  description: string;
  file_sha256: string;
  attachment_url: string;
  approval_policy: "ALL" | "ANY" | null;
  approver_ids: string[];
};
