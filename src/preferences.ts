import { apiFetch } from "./api";

export interface KodraPreferences {
  display_name: string; language: "en" | "rw"; timezone: string;
  default_mode: "ask" | "build"; build_mode: "auto" | "plan";
  theme: "dark" | "light" | "system";
  accent: "cyan" | "violet" | "emerald" | "amber";
  custom_instructions: string;
  response_style: "concise" | "balanced" | "detailed";
  preferred_framework: string; voice_language: "auto" | "en" | "rw";
  notifications: { build: boolean; billing: boolean; usage: boolean; security: boolean };
  data_improvement_consent: boolean; project_memory: boolean;
}
export const DEFAULT_PREFERENCES: KodraPreferences = {
  display_name: "", language: "en", timezone: "Africa/Kigali",
  default_mode: "ask", build_mode: "auto", theme: "dark", accent: "cyan",
  custom_instructions: "", response_style: "balanced",
  preferred_framework: "", voice_language: "auto",
  notifications: { build: true, billing: true, usage: true, security: true },
  data_improvement_consent: false, project_memory: true,
};
const KEY = "kodra.preferences.v1";
export function loadLocalPreferences(): KodraPreferences {
  try {
    const raw = JSON.parse(window.localStorage.getItem(KEY) || "{}");
    return { ...DEFAULT_PREFERENCES, ...raw,
      notifications: { ...DEFAULT_PREFERENCES.notifications, ...(raw.notifications || {}) } };
  } catch { return DEFAULT_PREFERENCES; }
}
export function saveLocalPreferences(p: KodraPreferences) {
  try { window.localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* private */ }
  applyPreferences(p);
}
const ACCENTS: Record<string, string> = {
  cyan: "#06b6d4", violet: "#8b5cf6", emerald: "#10b981", amber: "#f59e0b",
};
/** Theme/accent actually applied: light inverts the shell via CSS filter
 * variables; accent drives --kodra-accent used by highlights. */
export function applyPreferences(p: KodraPreferences) {
  const root = document.documentElement;
  const light = p.theme === "light" ||
    (p.theme === "system" && window.matchMedia?.("(prefers-color-scheme: light)").matches);
  root.dataset.kodraTheme = light ? "light" : "dark";
  root.style.setProperty("--kodra-accent", ACCENTS[p.accent] || ACCENTS.cyan);
  root.lang = p.language === "rw" ? "rw" : "en";
  try { window.localStorage.setItem("kodra.buildMode.v1", p.build_mode); } catch { /* */ }
}
export async function savePreferences(p: KodraPreferences, loggedIn: boolean) {
  saveLocalPreferences(p);
  if (!loggedIn) return p;
  const res = await apiFetch("/api/auth/preferences", {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preferences: p }),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.detail || "Could not save preferences.");
  const saved = { ...DEFAULT_PREFERENCES, ...data.preferences };
  saveLocalPreferences(saved);
  return saved;
}
