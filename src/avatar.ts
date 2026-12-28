/** Shared profile-picture state (PR #107).
 *
 * The picture itself is stored on the server user record (Postgres in
 * production) and fetched owner-only; this module only keeps the
 * in-memory copy so Sidebar / Settings / account menu stay in sync
 * without refetching. Nothing here is persisted to localStorage.
 */
import { useEffect, useState } from "react";
import { apiFetch } from "./api";

let current: string | null = null;
let loadedFor: string | null = null; // `${userId}:${avatar_updated_at}`
const listeners = new Set<(uri: string | null) => void>();

function emit() { for (const fn of listeners) fn(current); }

export function setAvatar(uri: string | null, version?: string | null) {
  current = uri;
  if (version !== undefined) loadedFor = version;
  emit();
}

export async function loadAvatar(userId: string | null,
                                 hasAvatar?: boolean,
                                 updatedAt?: string | null): Promise<string | null> {
  if (!userId || !hasAvatar) { setAvatar(null, null); return null; }
  const version = `${userId}:${updatedAt || ""}`;
  if (loadedFor === version && current) return current;
  try {
    const res = await apiFetch("/api/auth/profile-picture");
    const data = await res.json().catch(() => null);
    if (!res.ok) return current;
    setAvatar(data?.image_data_uri || null, version);
    return current;
  } catch { return current; }
}

export function useAvatar(userId: string | null, hasAvatar?: boolean,
                          updatedAt?: string | null): string | null {
  const [uri, setUri] = useState<string | null>(current);
  useEffect(() => {
    const fn = (next: string | null) => setUri(next);
    listeners.add(fn);
    void loadAvatar(userId, hasAvatar, updatedAt);
    return () => { listeners.delete(fn); };
  }, [userId, hasAvatar, updatedAt]);
  return uri;
}

export const AVATAR_MAX_BYTES = 10 * 1024 * 1024;
export const AVATAR_ACCEPT = "image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp";

export function validateAvatarFile(file: { type: string; size: number; name: string }): string | null {
  if (file.size > AVATAR_MAX_BYTES) return "That image is larger than 10 MB. Choose a smaller photo.";
  const okType = ["image/jpeg", "image/png", "image/webp"].includes(file.type);
  const okExt = /\.(jpe?g|png|webp)$/i.test(file.name || "");
  if (!okType && !okExt) return "That file is not a JPG, PNG or WebP image.";
  return null;
}

/** Crop transform math (shared by the modal + tests): the image is
 * shown in a square viewport, scaled to cover it, then zoomed /
 * panned / rotated. Returns the source rect to draw into 512x512. */
export function cropSourceRect(imgW: number, imgH: number, zoom: number,
                               panX: number, panY: number, rotation: number,
                               viewport = 288) {
  const rotated = ((rotation % 180) + 180) % 180 === 90;
  const effW = rotated ? imgH : imgW;
  const effH = rotated ? imgW : imgH;
  const cover = Math.max(viewport / effW, viewport / effH);
  const scale = cover * Math.max(1, zoom);
  const size = viewport / scale; // visible square in effective-image px
  const cx = effW / 2 - panX / scale;
  const cy = effH / 2 - panY / scale;
  const clamp = (v: number, max: number) =>
    Math.min(Math.max(v, 0), Math.max(0, max - size));
  return { sx: clamp(cx - size / 2, effW), sy: clamp(cy - size / 2, effH),
           size: Math.min(size, effW, effH), rotated };
}
