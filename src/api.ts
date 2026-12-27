/**
 * Shared API fetch helper.
 *
 * When the server is configured with KODRA_API_KEY, protected endpoints
 * require it. The key is kept in localStorage ("kodra_api_key") and sent
 * as X-API-Key; on a 401 the user is prompted for it once, it is stored,
 * and the request is retried once. With no key configured on the server,
 * behavior is identical to a plain fetch.
 */
import { sessionHeaders } from "./account";

const API_KEY_STORAGE_KEY = "kodra_api_key";

export function storedApiKey(): string | null {
  try {
    return window.localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function storeApiKey(key: string): void {
  try {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, key);
  } catch {
    // Storage unavailable (private mode etc.) - the retry below still
    // uses the entered key for this request.
  }
}

/**
 * Check a KODRA_API_KEY against a key-required admin endpoint without
 * prompting. Returns true when the server accepts the key, false when it
 * explicitly rejects it (401/403), and null when validation is impossible
 * (offline, backend down, or admin not configured) so the caller can
 * decide. The key is never logged.
 */
export async function validateAdminKey(key: string): Promise<boolean | null> {
  try {
    const response = await fetch("/v1/admin/keys", {
      headers: { "X-API-Key": key },
    });
    if (response.ok) return true;
    if (response.status === 401 || response.status === 403) return false;
    return null;
  } catch {
    return null;
  }
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const withKey = (key: string | null): RequestInit => {
    const headers = new Headers(init.headers);
    if (key) headers.set("X-API-Key", key);
    // Logged-in account session (paid app plan unlocks Build/GitHub Fix
    // without the admin key).
    for (const [name, value] of Object.entries(sessionHeaders())) {
      headers.set(name, value);
    }
    return { ...init, headers };
  };

  const response = await fetch(input, withKey(storedApiKey()));
  if (response.status !== 401) return response;

  const entered = window.prompt("This Kodra server requires an API key. Enter KODRA_API_KEY:");
  if (!entered) return response;
  storeApiKey(entered);
  return fetch(input, withKey(entered));
}
