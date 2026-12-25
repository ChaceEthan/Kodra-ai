/**
 * Shared API fetch helper.
 *
 * When the server is configured with KODRA_API_KEY, protected endpoints
 * require it. The key is kept in localStorage ("kodra_api_key") and sent
 * as X-API-Key; on a 401 the user is prompted for it once, it is stored,
 * and the request is retried once. With no key configured on the server,
 * behavior is identical to a plain fetch.
 */
const API_KEY_STORAGE_KEY = "kodra_api_key";

function storedApiKey(): string | null {
  try {
    return window.localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeApiKey(key: string): void {
  try {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, key);
  } catch {
    // Storage unavailable (private mode etc.) - the retry below still
    // uses the entered key for this request.
  }
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const withKey = (key: string | null): RequestInit => {
    const headers = new Headers(init.headers);
    if (key) headers.set("X-API-Key", key);
    return { ...init, headers };
  };

  const response = await fetch(input, withKey(storedApiKey()));
  if (response.status !== 401) return response;

  const entered = window.prompt("This Kodra server requires an API key. Enter KODRA_API_KEY:");
  if (!entered) return response;
  storeApiKey(entered);
  return fetch(input, withKey(entered));
}
