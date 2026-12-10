export class ApiError extends Error {
  constructor(
    public code: string,
    public status: number,
  ) {
    super(code);
  }
}
export async function api<T = Record<string, unknown>>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const csrf = document.cookie
    .split("; ")
    .find((item) => item.startsWith("npanel_csrf="))
    ?.split("=")
    .slice(1)
    .join("=");
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        ...(body instanceof FormData
          ? {}
          : { "Content-Type": "application/json" }),
        ...(csrf ? { "X-CSRF-Token": decodeURIComponent(csrf) } : {}),
      },
      ...(body === undefined
        ? {}
        : { body: body instanceof FormData ? body : JSON.stringify(body) }),
    });
  } catch {
    throw new ApiError("network_error", 0);
  }
  if (response.status === 204) return undefined as T;
  let result: unknown;
  try {
    result = await response.json();
  } catch {
    throw new ApiError(
      response.status >= 502 && response.status <= 504
        ? "server_unavailable"
        : response.ok
          ? "invalid_response"
          : "server_error",
      response.status,
    );
  }
  if (!response.ok) {
    const detail =
      result && typeof result === "object" && "detail" in result
        ? result.detail
        : null;
    const fallback =
      response.status >= 502 && response.status <= 504
        ? "server_unavailable"
        : response.status === 404
          ? "resource_not_found"
          : "server_error";
    throw new ApiError(
      typeof detail === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(detail)
        ? detail
        : fallback,
      response.status,
    );
  }
  return result as T;
}
export type Role = "ADMIN" | "ACCOUNTANT" | "PROJECT_MANAGER";
export type User = {
  can_preview?: boolean;
  preview?: { user_id: string; admin_name: string } | null;
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
  locale: string;
  totp_enabled: boolean;
  roles: Role[];
  project_ids: string[];
};
export type Project = {
  main_admin_id: string;
  approver_ids: string[];
  manager_ids: string[];
  id: string;
  code: string;
  name: string;
  status: string;
  approval_policy: "ALL" | "ANY";
  activity_type: "PAID" | "UNPAID";
  start_date?: string;
  end_date?: string | null;
  icon_name?: string | null;
  icon_url?: string | null;
};
export type DeviceSession = {
  id: string;
  current: boolean;
  user_agent: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
};
export type Audit = {
  id: string;
  event: string;
  actor_id: string | null;
  target_id: string | null;
  created_at: string;
};
