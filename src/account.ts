/**
 * Kodra user account (login session).
 *
 * One account, two separate entitlements:
 * - app_plan: Kodra subscription — using Kodra itself (chat/Build/GitHub Fix)
 * - api_plan: Kodra API subscription — API key + quota only
 * Buying one never grants the other.
 */
import { clearSessionKeys } from "./sessionKeys";

const SESSION_STORAGE_KEY = "kodra_session_token";
const USER_CACHE_KEY = "kodra_user_cache";

export interface KodraUser {
  id: string;
  email: string;
  app_plan: "free" | "pro" | "team" | string;
  app_subscription_status: string | null;
  app_current_period_end: string | null;
  api_plan: "free" | "pro" | "team" | string;
  api_subscription_status: string | null;
  has_paid_app: boolean;
  /** Server-decided (KODRA_ADMIN_EMAILS); gates Developer mode UI. */
  is_admin?: boolean;
  email_verified?: boolean;
  email_verification_enabled?: boolean;
  credits?: {
    month: string;
    credits_total: number;
    credits_used: number;
    credits_remaining: number;
    action_credits: Record<string, number>;
  };
  api_keys?: any[];
  preferences?: any;
  created_at?: string;
  has_avatar?: boolean;
  avatar_updated_at?: string | null;
}

export function storedSessionToken(): string | null {
  try {
    return window.localStorage.getItem(SESSION_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function storeSessionToken(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(SESSION_STORAGE_KEY, token);
    else window.localStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Storage unavailable; session just won't persist.
  }
}

export function sessionHeaders(): Record<string, string> {
  const token = storedSessionToken();
  return token ? { "X-Session-Token": token } : {};
}

export class AuthError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function authRequest(path: string, body?: unknown): Promise<any> {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json", ...sessionHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new AuthError(
      data?.error?.message || data?.detail || "Something went wrong. Try again.",
      res.status,
    );
  }
  return data;
}

/** Last known user, cached so a refresh renders logged-in immediately
 * instead of flashing Log in (and shifting the header) while /me loads.
 * The server still validates the token on every fetchMe. */
export function cachedUser(): KodraUser | null {
  if (!storedSessionToken()) return null;
  try {
    const raw = window.localStorage.getItem(USER_CACHE_KEY);
    return raw ? (JSON.parse(raw) as KodraUser) : null;
  } catch {
    return null;
  }
}

function cacheUser(user: KodraUser | null): void {
  try {
    if (user) window.localStorage.setItem(USER_CACHE_KEY, JSON.stringify(user));
    else window.localStorage.removeItem(USER_CACHE_KEY);
  } catch {
    // Storage unavailable; cache just won't persist.
  }
}

export async function signup(email: string, password: string): Promise<KodraUser> {
  const data = await authRequest("/api/auth/signup", { email, password });
  storeSessionToken(data.token);
  cacheUser(data.user as KodraUser);
  return data.user as KodraUser;
}

export async function login(email: string, password: string): Promise<KodraUser> {
  const data = await authRequest("/api/auth/login", { email, password });
  storeSessionToken(data.token);
  cacheUser(data.user as KodraUser);
  return data.user as KodraUser;
}

export async function logout(): Promise<void> {
  try {
    await authRequest("/api/auth/logout", {});
  } catch {
    // Local logout still applies.
  }
  storeSessionToken(null);
  cacheUser(null);
  // Just-generated API key plaintext lives only for this browser
  // session and must not survive logout.
  clearSessionKeys();
}

export async function fetchMe(): Promise<KodraUser | null> {
  if (!storedSessionToken()) return null;
  // Only a real 401/403 means the session is invalid/expired. Network
  // errors and 5xx (e.g. the free host waking up) are transient: keep
  // the token, retry briefly, and fall back to the cached user so a
  // refresh never logs the user out by accident.
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const data = await authRequest("/api/auth/me");
      cacheUser(data.user as KodraUser);
      return data.user as KodraUser;
    } catch (err) {
      if (err instanceof AuthError && (err.status === 401 || err.status === 403)) {
        storeSessionToken(null);
        cacheUser(null);
        return null;
      }
      if (attempt < 2) await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
    }
  }
  return cachedUser();
}

export function planLabel(plan: string | undefined): string {
  if (!plan || plan === "free") return "Free";
  return plan.charAt(0).toUpperCase() + plan.slice(1);
}

export async function verifyEmail(token: string): Promise<any> {
  return authRequest("/api/auth/verify-email", { token });
}

export async function resendVerification(): Promise<any> {
  return authRequest("/api/auth/resend-verification", {});
}

export async function forgotPassword(email: string): Promise<any> {
  return authRequest("/api/auth/forgot-password", { email });
}

export async function resetPassword(token: string, password: string): Promise<any> {
  return authRequest("/api/auth/reset-password", { token, password });
}
