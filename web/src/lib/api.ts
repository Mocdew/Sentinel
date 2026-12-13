// The typed client for the Sentinel API (amlengine/api). Same origin: Vite proxies /api in development,
// and `amlengine api serve` serves both in a deployment. The session lives in an HttpOnly cookie, so this
// file never sees or stores a token.
import type { Role } from "@/lib/snapshot";

export class ApiError extends Error {
  readonly status: number;
  readonly reason?: string;
  constructor(status: number, message: string, reason?: string) {
    super(message);
    this.status = status;
    this.reason = reason;
  }
}

type Unauthorized = (e: ApiError) => void;
let onUnauthorized: Unauthorized = () => {};
/** Called when any request finds the session gone (expired, signed out elsewhere, account changed). */
export function setUnauthorizedHandler(fn: Unauthorized) {
  onUnauthorized = fn;
}

export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = init.method ?? "GET";
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(init.body === undefined ? {} : { "Content-Type": "application/json" }),
        // Required on every write: the server refuses writes without it (forged cross-site requests).
        ...(method === "GET" ? {} : { "X-Sentinel": "1" }),
      },
      method,
    });
  } catch {
    throw new ApiError(0, "Sentinel's server is not answering. Check that `amlengine api serve` is running.");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new ApiError(res.status, data.error ?? `The server answered ${res.status}.`, data.reason);
    // A failed sign-in is also a 401, but it is the sign-in form's business, not a lost session.
    if (res.status === 401 && path !== "/session") onUnauthorized(err);
    throw err;
  }
  return data as T;
}

export interface PublicFacts {
  policies: number;
  profile_version: number | null;
  users_set_up: boolean;
  /** `amlengine api serve --demo`: a separate copy with invented watcher proposals. */
  demo: boolean;
}

export interface Meta {
  user: { name: string; role: Role; title: string };
  can: string[];
  sees_personal_data: boolean;
  roles: Record<Role, string>;
  policy_titles: Record<string, string>;
  session_minutes: number;
  demo: boolean;
}
