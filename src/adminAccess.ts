/**
 * Who may see Developer mode (toggle + developer tools).
 *
 * Admin is decided server-side: either the signed-in account is an
 * admin account (`is_admin` from /api/auth/me, driven by the
 * KODRA_ADMIN_EMAILS env list), or this browser holds an admin
 * KODRA_API_KEY that the server has validated. A normal user — and a
 * stale `kodra.developerMode.v1` localStorage flag left on a shared
 * device — sees no toggle and no developer tools.
 */
export function canSeeDeveloperMode(
  user: { is_admin?: boolean } | null | undefined,
  adminKeyValidated: boolean,
): boolean {
  return user?.is_admin === true || adminKeyValidated === true;
}

export function effectiveDeveloperMode(
  preference: boolean,
  user: { is_admin?: boolean } | null | undefined,
  adminKeyValidated: boolean,
): boolean {
  return preference === true && canSeeDeveloperMode(user, adminKeyValidated);
}

/**
 * Run mode was removed from the UI completely (Isaac 2026-12-27):
 * everyone, admin included, sees Ask / Build only. The backend
 * endpoint stays internal; GitHub Fix is via the + menu. A stale
 * persisted "run" selection always falls back to Ask.
 */
export type VisibleAgentMode = "ask" | "build" | "run";

export function visibleAgentModes(): VisibleAgentMode[] {
  return ["ask", "build"];
}

export function effectiveAgentMode(
  mode: VisibleAgentMode,
): VisibleAgentMode {
  return mode === "run" ? "ask" : mode;
}
