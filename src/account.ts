/**
 * Kodra user account (login session).
 *
 * One account, two separate entitlements:
 * - app_plan: Kodra subscription — using Kodra itself (chat/Run/GitHub Fix)
 * - api_plan: Kodra API subscription — API key + quota only
 * Buying one never grants the other.
 */
import { clearSessionKeys } from "./sessionKeys";

const SESSION_STORAGE_KEY = "kodra_session_token";

export interface KodraUser {
  id: string;
  email: string;
  app_plan: "free" | "pro" | "team" | string;
  app_subscription_status: string | null;
  app_current_period_end: string | null;
  api_plan: "free" | "pro" | "team" | string;
  api_subscription_status: string | null;
  has_paid_app: boolean;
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

async function authRequest(path: string, body?: unknown): Promise<any> {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json", ...sessionHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(
      data?.error?.message || data?.detail || "Something went wrong. Try again.",
    );
  }
  return data;
}

export async function signup(email: string, password: string): Promise<KodraUser> {
  const data = await authRequest("/api/auth/signup", { email, password });
  storeSessionToken(data.token);
  return data.user as KodraUser;
}

export async function login(email: string, password: string): Promise<KodraUser> {
  const data = await authRequest("/api/auth/login", { email, password });
  storeSessionToken(data.token);
  return data.user as KodraUser;
}

export async function logout(): Promise<void> {
  try {
    await authRequest("/api/auth/logout", {});
  } catch {
    // Local logout still applies.
  }
  storeSessionToken(null);
  // Just-generated API key plaintext lives only for this browser
  // session and must not survive logout.
  clearSessionKeys();
}

export async function fetchMe(): Promise<KodraUser | null> {
  if (!storedSessionToken()) return null;
  try {
    const data = await authRequest("/api/auth/me");
    return data.user as KodraUser;
  } catch {
    storeSessionToken(null);
    return null;
  }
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
