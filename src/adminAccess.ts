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
 * Run mode is an admin/developer tool (it can change server files).
 * Normal, anonymous and paid users see Ask / Build only; Run appears
 * only for an admin account or a validated admin key — the same gate
 * as Developer mode. GitHub Fix stays available via the + menu.
 */
export type VisibleAgentMode = "ask" | "build" | "run";

export function visibleAgentModes(isAdmin: boolean): VisibleAgentMode[] {
  return isAdmin ? ["ask", "build", "run"] : ["ask", "build"];
}

/** A persisted/selected Run falls back to Ask for non-admins. */
export function effectiveAgentMode(
  mode: VisibleAgentMode,
  isAdmin: boolean,
): VisibleAgentMode {
  return mode === "run" && !isAdmin ? "ask" : mode;
}
