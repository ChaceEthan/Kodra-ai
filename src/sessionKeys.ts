/**
 * Plaintext API keys generated in this browser tab/session only.
 *
 * The backend stores only a hash, so an old key can never be retrieved.
 * Keeping the just-generated plaintext in sessionStorage lets the user
 * reveal/copy it again after navigating or refreshing in the same tab.
 * It is never written to localStorage, never logged, and is cleared on
 * logout and when the key is revoked.
 */
const STORAGE_KEY = "kodra.sessionApiKeys.v1";

type SessionKeyMap = Record<string, string>;

function readMap(): SessionKeyMap {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const out: SessionKeyMap = {};
    for (const [k, v] of Object.entries(parsed)) {
      if (typeof v === "string" && v.startsWith("kodra_live_")) out[k] = v;
    }
    return out;
  } catch {
    return {};
  }
}

function writeMap(map: SessionKeyMap): void {
  try {
    if (Object.keys(map).length === 0) window.sessionStorage.removeItem(STORAGE_KEY);
    else window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Storage unavailable; the key simply won't survive a refresh.
  }
}

/** Server key_prefix is "kodra_live_" + 6 chars. */
export function keyPrefixOf(plaintext: string): string {
  return plaintext.slice(0, "kodra_live_".length + 6);
}

export function rememberSessionKey(plaintext: string, keyId?: string | null): void {
  if (!plaintext.startsWith("kodra_live_")) return;
  const map = readMap();
  map[`prefix:${keyPrefixOf(plaintext)}`] = plaintext;
  if (keyId) map[`id:${keyId}`] = plaintext;
  writeMap(map);
}

export function sessionKeyFor(record: {
  id?: string | null;
  key_prefix?: string | null;
}): string | null {
  const map = readMap();
  if (record.id && map[`id:${record.id}`]) return map[`id:${record.id}`];
  if (record.key_prefix && map[`prefix:${record.key_prefix}`]) {
    return map[`prefix:${record.key_prefix}`];
  }
  return null;
}

export function forgetSessionKey(record: {
  id?: string | null;
  key_prefix?: string | null;
}): void {
  const map = readMap();
  const plaintext = sessionKeyFor(record);
  if (record.id) delete map[`id:${record.id}`];
  if (record.key_prefix) delete map[`prefix:${record.key_prefix}`];
  if (plaintext) {
    for (const [k, v] of Object.entries(map)) {
      if (v === plaintext) delete map[k];
    }
  }
  writeMap(map);
}

export function clearSessionKeys(): void {
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing to clear.
  }
}

export function maskApiKey(plaintext: string): string {
  return `${keyPrefixOf(plaintext)}••••••••••••••••`;
}
