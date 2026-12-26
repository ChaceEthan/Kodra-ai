// User-facing errors: never show provider/model internals to normal users.
const INTERNAL =
  /gemini|fallback|kodragpt|provider|finishreason|malformed|quota|token|window|api[_ ]?key|github_token|traceback|http \d{3}|render|checkpoint|brain|local step|empty response|rate.?limit|--max-steps|max_steps|stopped after \d+ steps/i;

export function hasInternals(text: unknown): boolean {
  return INTERNAL.test(String(text ?? ""));
}

export function friendlyError(raw: unknown): string {
  const text = String(raw ?? "");
  const low = text.toLowerCase();
  if (/already running|already in progress|busy|429|quota|rate.?limit|too many/.test(low))
    return "Kodra is busy right now. Try again in a minute.";
  if (/--max-steps|max_steps|stopped after \d+ steps/.test(low))
    return "Kodra couldn't finish that. Try a smaller, more specific task.";
  if (/timeout|timed out/.test(low))
    return "That took too long. Try a smaller, more specific task.";
  if (/unauthorized|401|403/.test(low))
    return "You don't have access to do that. Check your key and try again.";
  if (!hasInternals(text) && text.trim() && text.length <= 200) return text;
  return "Kodra couldn't complete that. Try a smaller, more specific task.";
}
